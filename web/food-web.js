/* A biome's food web and the what-if check (world/food_web.py), opened from
   a biome's or a species' dossier. The web is drawn plants at the bottom and
   hunters at the top; a species picked on it shows what it eats, and the
   author can draw a link of their own, cut an assumed one, say what the
   species is, or ask what would follow if it vanished from the biome or
   arrived in it. The links saved here describe feeding only: they never move
   a range. The dialog is built here on first use. */
(function attachAtlasFoodWeb(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasFoodWeb = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function foodWebModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const percent = share => `${Math.round(Number(share || 0) * 100)}%`;
  const ORIGIN_LABELS = () => ({
    assumed: t('assumed'), species: t('from the Species editor'), authored: t('yours'),
  });
  const ROW_WIDTH = 880;
  const NODE_HEIGHT = 26;
  const LAYER_GAP = 64;

  let host = null;
  let current = null;
  let version = 0;

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'food-web';
    host.className = 'food-web';
    host.setAttribute('aria-labelledby', 'food-web-title');
    host.innerHTML = `<div class="modal-head food-web-head"><div><span class="eyebrow">${escape(t('Food web'))}</span>
      <h2 id="food-web-title"></h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close food web'))}">&times;</button></div>
      <div class="food-web-tools">
        <label><span>${escape(t('Biome'))}</span><select id="food-web-biome"></select></label>
        <label><span>${escape(t('Bring in'))}</span><select id="food-web-arrival"></select></label>
        <button type="button" class="btn btn-ghost btn-sm" data-food-web-action="arrive">${escape(t('What if it arrived?'))}</button>
      </div>
      <div class="modal-body food-web-body" id="food-web-body" tabindex="-1">
        <div class="food-web-picture" id="food-web-picture"></div>
        <div class="food-web-side">
          <section id="food-web-detail" aria-live="polite"></section>
          <section id="food-web-cascade" aria-live="polite"></section>
        </div>
      </div>
      <div class="modal-foot food-web-foot"><p class="side-note" id="food-web-caveat"></p>
        <p id="food-web-status" role="status" aria-live="polite" data-panel-status></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => close());
    host.querySelector('#food-web-biome').addEventListener('change', event => load({ biome: event.target.value }));
    host.addEventListener('click', onClick);
    host.addEventListener('keydown', event => {
      const node = event.target.closest?.('[data-food-web-node]');
      if (node && (event.key === 'Enter' || event.key === ' ')) {
        event.preventDefault();
        select(node.dataset.foodWebNode);
      }
    });
    return host;
  }

  function status(text) {
    const el = host?.querySelector('#food-web-status');
    if (el) el.textContent = text;
  }

  function url(path, values) {
    const query = Object.entries(values).filter(([, value]) => value !== undefined && value !== '')
      .map(([key, value]) => `${key}=${encodeURIComponent(value)}`).join('&');
    return `/api/worlds/${encodeURIComponent(current.worldId)}/${path}${query ? `?${query}` : ''}`;
  }

  async function load({ biome, species } = {}) {
    const mine = ++version;
    status(t('Reading the food web…'));
    try {
      const response = await current.fetch(url('food-web', { biome, species }));
      const body = await response.json();
      if (mine !== version) return;
      if (!response.ok) throw new Error(body.error || t('The food web could not be read.'));
      current.data = sayAll(body);
      current.cascade = null;
      if (!current.data.nodes.some(node => node.id === current.selected)) {
        current.selected = species && current.data.nodes.some(node => node.id === species) ? species : null;
      }
      render();
      status('');
    } catch (error) {
      if (mine !== version) return;
      status(error.message);
    }
  }

  /* Rows of nodes per layer, plants at the bottom. */
  function layout(nodes) {
    const layers = new Map();
    for (const node of nodes) {
      if (!layers.has(node.layer)) layers.set(node.layer, []);
      layers.get(node.layer).push(node);
    }
    const order = [...layers.keys()].sort((a, b) => b - a);
    const places = new Map();
    let y = 16;
    for (const layer of order) {
      let x = 8;
      for (const node of layers.get(layer)) {
        const width = Math.max(64, 14 + String(node.name).length * 6.6);
        if (x + width > ROW_WIDTH - 8 && x > 8) {
          x = 8;
          y += NODE_HEIGHT + 12;
        }
        places.set(node.id, { x, y, width });
        x += width + 10;
      }
      y += NODE_HEIGHT + LAYER_GAP;
    }
    return { places, height: y - LAYER_GAP + 16 };
  }

  function pictureHtml(data) {
    const { places, height } = layout(data.nodes);
    const effects = new Map((current.cascade?.changes || []).map(row => [row.id, row.effect]));
    const near = new Set();
    for (const link of data.links) {
      if (link.source === current.selected) near.add(link.target);
      if (link.target === current.selected) near.add(link.source);
    }
    const lines = data.links.map(link => {
      const a = places.get(link.source);
      const b = places.get(link.target);
      if (!a || !b) return '';
      const lit = current.selected && (link.source === current.selected || link.target === current.selected);
      return `<line x1="${a.x + a.width / 2}" y1="${a.y + NODE_HEIGHT}" x2="${b.x + b.width / 2}" y2="${b.y}"
        class="food-web-link" data-relation="${escape(link.relation)}" data-origin="${escape(link.origin)}"${lit ? ' data-lit="true"' : ''}/>`;
    }).join('');
    const boxes = data.nodes.map(node => {
      const place = places.get(node.id);
      const effect = effects.get(node.id) || '';
      const dim = current.selected && node.id !== current.selected && !near.has(node.id);
      return `<g class="food-web-node" data-food-web-node="${escape(node.id)}" data-level="${escape(node.level)}"
          data-origin="${escape(node.origin)}"${effect ? ` data-effect="${escape(effect)}"` : ''}${node.id === current.selected ? ' data-selected="true"' : ''}${dim ? ' data-dim="true"' : ''}
          role="button" tabindex="0" aria-label="${escape(`${node.name} · ${levelLabel(node.level)}`)}">
        <rect x="${place.x}" y="${place.y}" width="${place.width}" height="${NODE_HEIGHT}" rx="4"/>
        <text x="${place.x + place.width / 2}" y="${place.y + 17}" text-anchor="middle">${escape(node.name)}</text></g>`;
    }).join('');
    return `<svg viewBox="0 0 ${ROW_WIDTH} ${height}" width="100%" role="group" aria-label="${escape(t('Who eats whom in {biome}', { biome: data.name }))}">
      ${lines}${boxes}</svg>
      <p class="side-note">${escape(t('Lines run from an eater down to its food; dashed lines are a need, not a meal.'))}</p>`;
  }

  function levelLabel(level) {
    return (current?.data?.levels || []).find(row => row.id === level)?.label || level;
  }

  function nameOf(id) {
    return current.data.nodes.find(node => node.id === id)?.name || id;
  }

  function detailHtml() {
    const data = current.data;
    const node = data.nodes.find(row => row.id === current.selected);
    if (!node) {
      return `<p class="side-note">${escape(t('Pick a species on the web to see what it eats and to ask what would follow if it vanished.'))}</p>`;
    }
    const origins = ORIGIN_LABELS();
    const eats = data.links.filter(link => link.source === node.id);
    const eatenBy = data.links.filter(link => link.target === node.id && link.relation === 'eats');
    const cut = (data.cut || []).filter(link => link.source === node.id);
    const others = data.nodes.filter(row => row.id !== node.id && !eats.some(link => link.target === row.id));
    const linkRow = link => {
      const action = link.origin === 'authored' ? 'unlink' : link.origin === 'assumed' ? 'cut' : '';
      const label = link.relation === 'eats' ? t('eats {name}', { name: nameOf(link.target) })
        : t('needs {name}', { name: nameOf(link.target) });
      return `<li>${escape(label)} <small>${escape(origins[link.origin] || '')}</small>${action ? `
        <button type="button" class="btn btn-ghost btn-sm" data-food-web-action="${action}" data-target="${escape(link.target)}"
          data-relation="${escape(link.relation)}">${escape(action === 'cut' ? t('Cut') : t('Remove'))}</button>` : ''}</li>`;
    };
    const levels = (data.levels || []).map(row =>
      `<option value="${escape(row.id)}"${row.id === node.level ? ' selected' : ''}>${escape(row.label)}</option>`).join('');
    return `<h3>${escape(node.name)}</h3>
      <p class="side-note">${escape(node.origin === 'introduced' ? t('Brought in for the check') : t('Can live on {share} of this biome', { share: percent(node.share) }))}</p>
      <label><span>${escape(t('In the web'))}</span><select id="food-web-level">${levels}</select></label>
      ${node.role_authored ? `<button type="button" class="btn btn-ghost btn-sm" data-food-web-action="role-reset">${escape(t('Use the assumed role'))}</button>` : ''}
      <h4>${escape(t('What it eats'))}</h4>
      ${eats.length ? `<ul class="food-web-list">${eats.map(linkRow).join('')}</ul>` : `<p class="side-note">${escape(t('Nothing here that it eats.'))}</p>`}
      ${cut.length ? `<p class="side-note">${escape(t('Cut: {names}', { names: cut.map(link => nameOf(link.target)).join(', ') }))}</p>
        ${cut.map(link => `<button type="button" class="btn btn-ghost btn-sm" data-food-web-action="restore" data-target="${escape(link.target)}">${escape(t('Restore {name}', { name: nameOf(link.target) }))}</button>`).join('')}` : ''}
      <div class="food-web-add">
        <label><span>${escape(t('Add'))}</span><select id="food-web-target">${others.map(row =>
          `<option value="${escape(row.id)}">${escape(row.name)}</option>`).join('')}</select></label>
        <label><span>${escape(t('Link'))}</span><select id="food-web-relation">
          <option value="eats">${escape(t('It eats this'))}</option>
          <option value="depends_on">${escape(t('It needs this'))}</option></select></label>
        <button type="button" class="btn btn-ghost btn-sm" data-food-web-action="link"${others.length ? '' : ' disabled'}>${escape(t('Add link'))}</button>
      </div>
      <h4>${escape(t('Eaten by'))}</h4>
      <p>${escape(eatenBy.length ? eatenBy.map(link => nameOf(link.source)).join(', ') : t('Nothing here hunts it.'))}</p>
      <button type="button" class="btn btn-primary btn-sm" data-food-web-action="vanish">${escape(t('What if it vanished?'))}</button>`;
  }

  function cascadeHtml() {
    const result = current.cascade;
    if (!result) return '';
    const title = result.change === 'remove' ? t('If {name} vanished', { name: result.species_name })
      : t('If {name} arrived', { name: result.species_name });
    const rows = (result.changes || []).map(row => `<li data-effect="${escape(row.effect)}"><b>${escape(row.name)}</b>
      <span class="food-web-effect">${escape(row.label)}</span>${row.why?.length ? `<small>${escape(row.why.join('; '))}</small>` : ''}</li>`).join('');
    return `<h3>${escape(title)} <span class="ms-badge ms-badge-suggestion">${escape(t('estimate'))}</span></h3>
      ${result.note ? `<p class="side-note">${escape(result.note)}</p>` : ''}
      ${rows ? `<ol class="food-web-changes">${rows}</ol>` : ''}
      ${result.changes?.length === 1 ? `<p class="side-note">${escape(t('Nothing else here changes much.'))}</p>` : ''}
      <p class="side-note">${escape(result.caveat || '')}</p>
      <button type="button" class="btn btn-ghost btn-sm" data-food-web-action="clear">${escape(t('Clear the check'))}</button>`;
  }

  function render() {
    const data = current.data;
    host.querySelector('#food-web-title').textContent = data.name;
    host.querySelector('#food-web-biome').innerHTML = (data.biomes || []).map(row =>
      `<option value="${escape(row.id)}"${row.id === data.biome ? ' selected' : ''}>${escape(row.name)}</option>`).join('');
    host.querySelector('#food-web-arrival').innerHTML = (data.candidates || []).map(row =>
      `<option value="${escape(row.id)}">${escape(row.name)}</option>`).join('');
    host.querySelector('[data-food-web-action="arrive"]').disabled = !(data.candidates || []).length;
    host.querySelector('#food-web-picture').innerHTML = pictureHtml(data);
    host.querySelector('#food-web-detail').innerHTML = detailHtml();
    host.querySelector('#food-web-cascade').innerHTML = cascadeHtml();
    host.querySelector('#food-web-caveat').textContent = data.caveat || '';
    host.querySelector('#food-web-level')?.addEventListener('change', event =>
      save({ action: 'role', source: current.selected, level: event.target.value }));
  }

  function select(id) {
    current.selected = current.selected === id ? null : id;
    render();
  }

  async function check(species, change) {
    const mine = ++version;
    status(t('Working out what follows…'));
    try {
      const response = await current.fetch(url('food-web/cascade', { biome: current.data.biome, species, change }));
      const body = await response.json();
      if (mine !== version) return;
      if (!response.ok) throw new Error(body.error || t('The check could not be made.'));
      current.cascade = sayAll(body);
      if (change === 'introduce') {
        // The arrival joins the drawing for as long as the check is shown.
        const reading = await current.fetch(url('food-web', { biome: current.data.biome, extra: species }));
        const fresh = reading.ok ? sayAll(await reading.json()) : null;
        if (mine !== version) return;
        if (fresh) current.data = fresh;
      }
      render();
      status('');
    } catch (error) {
      if (mine !== version) return;
      status(error.message);
    }
  }

  async function save(command) {
    status(t('Saving…'));
    try {
      const response = await current.fetch(`/api/worlds/${encodeURIComponent(current.worldId)}/food-web`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...command, revision: current.data.revision }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || t('The food web could not be saved.'));
      await load({ biome: current.data.biome });
      status(t('Saved.'));
    } catch (error) {
      status(error.message);
      if (current?.data) await load({ biome: current.data.biome });
    }
  }

  function onClick(event) {
    const node = event.target.closest?.('[data-food-web-node]');
    if (node) {
      select(node.dataset.foodWebNode);
      return;
    }
    const button = event.target.closest?.('[data-food-web-action]');
    if (!button || !current?.data) return;
    const action = button.dataset.foodWebAction;
    const source = current.selected;
    if (action === 'vanish' && source) check(source, 'remove');
    else if (action === 'arrive') {
      const species = host.querySelector('#food-web-arrival').value;
      if (species) {
        current.selected = species;
        check(species, 'introduce');
      }
    } else if (action === 'clear') {
      current.cascade = null;
      load({ biome: current.data.biome });
    } else if (action === 'link' && source) {
      save({ action: 'link', source, target: host.querySelector('#food-web-target').value,
        relation: host.querySelector('#food-web-relation').value });
    } else if (action === 'unlink' && source) {
      save({ action: 'unlink', source, target: button.dataset.target, relation: button.dataset.relation });
    } else if (action === 'cut' && source) {
      save({ action: 'cut', source, target: button.dataset.target });
    } else if (action === 'restore' && source) {
      save({ action: 'restore', source, target: button.dataset.target });
    } else if (action === 'role-reset' && source) {
      save({ action: 'role', source, level: '' });
    }
  }

  /* Opens the dialog: { document, fetch, worldId, biome?, species? }. A
     species opens the biome it holds most of, with it picked. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    current = {
      worldId: options.worldId, fetch: options.fetch || ((...args) => globalThis.fetch(...args)),
      data: null, selected: options.species || null, cascade: null,
    };
    host.querySelector('#food-web-title').textContent = t('Reading the food web…');
    for (const id of ['food-web-picture', 'food-web-detail', 'food-web-cascade']) host.querySelector(`#${id}`).innerHTML = '';
    if (!host.open) host.showModal?.();
    load({ biome: options.biome ?? '', species: options.species || '' });
    return host;
  }

  function close() {
    version++;
    if (host?.open) host.close();
  }

  return { open, close, layout };
}));
