/* Detail sections: edit a rectangle at the world's grid, then bake it finer.

The record lives beside the world (POST /api/worlds/{id}/detail-sections).
A section is stale once a sculpt stroke, stamp, coast lasso, painted biome
or river/lake edit inside it is newer than its last bake. The map and the
globe outline those sections until a bake, which is quoted by the costed-jobs
precheck before it runs.
*/
(function () {
  'use strict';

  const language = () => globalThis.AtlasInterfaceLanguage;

  function say(message, english) {
    return language()?.say?.(message, english) ?? english ?? '';
  }

  function text(key, values) {
    return language()?.t?.(key, values) ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (
      values && name in values ? String(values[name]) : match));
  }

  function worldId() {
    // `state` is a top-level binding of app.js, not a window property.
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  function panel() {
    return document.getElementById('detail-sections-panel');
  }

  async function post(body) {
    const id = worldId();
    if (!id) return { ok: false, body: {} };
    const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/detail-sections`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    let payload = {};
    try {
      payload = await response.json();
    } catch (_error) {
      payload = {};
    }
    return { ok: response.ok, status: response.status, body: payload };
  }

  function pendingEdits() {
    const pending = globalThis.mapEditor?.pendingEdits || {};
    return []
      .concat(pending.elevation_nudges || [], pending.feature_removals || [])
      .filter(edit => edit && typeof edit === 'object');
  }

  function placeOverlay() {
    const image = document.getElementById('active-map-img');
    const svg = document.getElementById('detail-section-overlay');
    const host = document.getElementById('map-container');
    if (!image || !svg || !host) return;
    const imageBox = image.getBoundingClientRect();
    const hostBox = host.getBoundingClientRect();
    svg.style.left = `${imageBox.left - hostBox.left}px`;
    svg.style.top = `${imageBox.top - hostBox.top}px`;
    svg.style.width = `${imageBox.width}px`;
    svg.style.height = `${imageBox.height}px`;
  }

  function ring(bounds) {
    const geometry = globalThis.AtlasMapGeometry;
    if (!geometry?.latLonToFraction) return '';
    const [south, north, west, east] = bounds.map(Number);
    if (![south, north, west, east].every(Number.isFinite)) return '';
    const steps = 12;
    const points = [];
    const push = (lat, lon) => {
      const fraction = geometry.latLonToFraction(lat, lon);
      if (!fraction || !Number.isFinite(fraction.x) || !Number.isFinite(fraction.y)) return;
      points.push([fraction.x * 1000, fraction.y * 500]);
    };
    for (let index = 0; index <= steps; index += 1) {
      push(south, west + (east - west) * index / steps);
    }
    for (let index = 1; index <= steps; index += 1) {
      push(south + (north - south) * index / steps, east);
    }
    for (let index = 1; index <= steps; index += 1) {
      push(north, east - (east - west) * index / steps);
    }
    for (let index = 1; index < steps; index += 1) {
      push(north - (north - south) * index / steps, west);
    }
    if (points.length < 4) return '';
    return `${points.map(([x, y], index) => `${index ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join(' ')} Z`;
  }

  function draw(sections) {
    const svg = document.getElementById('detail-section-overlay');
    if (!svg) return;
    svg.replaceChildren();
    const stale = (sections || []).some(section => section.stale);
    svg.dataset.stale = stale ? '1' : '0';
    // The hidden property does not reflect on this SVG, so the attribute
    // has to be set and cleared by name or the outline stays display:none.
    svg.toggleAttribute('hidden', !(sections || []).length);
    for (const section of sections || []) {
      const path = ring(section.bounds || []);
      if (!path) continue;
      const node = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      node.setAttribute('d', path);
      if (section.stale) node.dataset.stale = '1';
      svg.appendChild(node);
    }
    placeOverlay();
    globalThis.planetGlobe?.showDetailSections?.(sections || []);
  }

  function showStatus(record, fallback) {
    const status = document.getElementById('detail-sections-status');
    if (!status) return;
    const message = record?.i18n?.error
      ? say(record.i18n.error, record.error)
      : (fallback || '');
    status.textContent = message;
  }

  function render(record) {
    const root = panel();
    if (!root || !record) return;
    const notice = document.getElementById('detail-sections-notice');
    if (notice) notice.textContent = say(record.i18n?.notice, record.notice);
    const form = document.getElementById('detail-sections-form');
    if (form) form.hidden = record.supported === false;
    const list = document.getElementById('detail-sections-list');
    if (!list) return;
    list.replaceChildren();
    if (record.supported === false) {
      draw([]);
      return;
    }
    const sections = record.sections || [];
    if (!sections.length) {
      const empty = document.createElement('li');
      empty.textContent = text('No detail section yet. Add one, then edits inside it can be baked.');
      list.appendChild(empty);
    }
    for (const section of sections) {
      const item = document.createElement('li');
      item.className = 'detail-section-row';
      item.dataset.sectionId = section.id;
      const name = document.createElement('strong');
      name.textContent = section.name || '';
      item.appendChild(name);
      const note = document.createElement('p');
      note.textContent = [say(section.i18n?.note, section.note), say(section.i18n?.detail, section.detail)]
        .filter(Boolean).join(' ');
      item.appendChild(note);
      const actions = document.createElement('div');
      actions.className = 'detail-section-actions';
      const bake = document.createElement('button');
      bake.type = 'button';
      bake.className = 'btn btn-secondary btn-sm';
      bake.dataset.detailBake = section.id;
      bake.textContent = text('Bake');
      bake.addEventListener('click', () => bakeSection(section.id, item));
      actions.appendChild(bake);
      const cost = document.createElement('p');
      cost.className = 'detail-section-cost';
      actions.appendChild(cost);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn-secondary btn-sm';
      remove.dataset.detailRemove = section.id;
      remove.textContent = text('Remove');
      remove.addEventListener('click', () => askRemoveSection(section));
      actions.appendChild(remove);
      item.appendChild(actions);
      list.appendChild(item);
      quote(section.id, cost);
    }
    draw(sections);
  }

  async function quote(id, node) {
    const review = await post({ action: 'bake', id, estimate_only: true });
    if (!node.isConnected) return;
    node.textContent = review.body?.cost
      ? (globalThis.AtlasJobCosts?.text?.(review.body.cost) || '')
      : say(review.body?.i18n?.error, review.body?.error);
  }

  async function refresh() {
    if (!panel() || !worldId()) return;
    const edits = pendingEdits();
    const response = await post(edits.length ? { action: 'note', edits } : { action: 'list' });
    if (response.ok) render(response.body);
  }

  async function bakeSection(id, item) {
    const status = item?.querySelector('.detail-section-cost');
    const show = value => { if (status) status.textContent = value || ''; };
    const send = async payload => post(payload);
    const result = globalThis.AtlasJobCosts?.start
      ? await globalThis.AtlasJobCosts.start(send, { action: 'bake', id }, show)
      : await send({ action: 'bake', id });
    if (!result.ok) {
      showStatus(result.body, say(result.body?.i18n?.error, result.body?.error));
      return;
    }
    if (result.body?.sections) render(result.body);
  }

  async function askRemoveSection(section) {
    const ask = globalThis.AtlasEditorBridge?.requestConfirmation || globalThis.requestConfirmation;
    const name = section.name || section.id;
    if (typeof ask === 'function' && !await ask({
      title: text('Delete {name}? This cannot be undone.', { name }),
      confirmLabel: text('Delete'),
    })) return;
    await removeSection(section.id);
  }

  async function removeSection(id) {
    const result = await post({ action: 'remove', id });
    if (result.ok) render(result.body);
    else showStatus(result.body, say(result.body?.i18n?.error, result.body?.error));
  }

  function bind() {
    const form = document.getElementById('detail-sections-form');
    if (!form || form.dataset.bound === '1') return;
    form.dataset.bound = '1';
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const result = await post({
        action: 'add',
        name: document.getElementById('detail-section-name')?.value || '',
        south: document.getElementById('detail-section-south')?.value,
        north: document.getElementById('detail-section-north')?.value,
        west: document.getElementById('detail-section-west')?.value,
        east: document.getElementById('detail-section-east')?.value,
        factor: document.getElementById('detail-section-factor')?.value,
      });
      if (!result.ok) {
        showStatus(result.body, say(result.body?.i18n?.error, result.body?.error));
        return;
      }
      const noted = await post({ action: 'note', edits: pendingEdits() });
      render(noted.ok ? noted.body : result.body);
      showStatus(null, '');
    });
    document.addEventListener('cartovox:pending-edits', event => {
      if (!event.detail?.worldId || event.detail.worldId === worldId()) refresh();
    });
    document.addEventListener('cartovox:projection-changed', () => {
      const svg = document.getElementById('detail-section-overlay');
      if (svg && !svg.hasAttribute('hidden')) refresh();
    });
    window.addEventListener('cartovox:world-opened', () => refresh());
    window.addEventListener('resize', placeOverlay);
    refresh();
  }

  bind();
  document.addEventListener('DOMContentLoaded', bind);
}());
