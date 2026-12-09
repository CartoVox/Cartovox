/* Authored world trade routes use the same canon document as the trade page. */
(function attachAtlasTradeRoutes(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTradeRoutes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function tradeRoutesModule() {
  'use strict';
  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const MAX_POINTS = 500;

  function create({ host, state, fetch, escape, redraw, confirm }) {
    let world = null;
    let routes = [];
    let draft = null;
    let selected = null;
    let moving = false;
    let busy = false;
    let message = '';
    let token = 0;

    function stopPicking() {
      if (state.mapPickHandler === pick) state.mapPickHandler = null;
      moving = false;
    }

    function paint() {
      host.innerHTML = `<div class="trade-route-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-trade-route="draw"${busy || draft ? ' disabled' : ''}>${escape(t('Draw route'))}</button>
        </div>
        ${draft ? `<form data-trade-route-form>
          <fieldset${busy ? ' disabled' : ''}>
            <label><span>${escape(t('Name'))}</span><input name="title" maxlength="120" required value="${escape(draft.title)}"></label>
            <label><span>${escape(t('Notes'))}</span><textarea name="notes" maxlength="1200" rows="2">${escape(draft.notes)}</textarea></label>
            <p class="side-note">${escape(moving ? t('Click the map to move the selected point.')
              : t('Click the map to add points. Select a point to move or remove it.'))}</p>
            <label><span>${escape(t('Route point'))}</span><select name="point">
              <option value="">${escape(t('Select a point'))}</option>
              ${draft.coordinates.map((point, index) => `<option value="${index}"${selected === index ? ' selected' : ''}>${escape(t('Point {number}', { number: index + 1 }))}</option>`).join('')}
            </select></label>
            <div class="trade-route-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-trade-route="move"${selected == null ? ' disabled' : ''} aria-pressed="${moving}">${escape(t('Move point'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-trade-route="remove-point"${selected == null ? ' disabled' : ''}>${escape(t('Remove point'))}</button>
              <button type="submit" class="btn btn-primary btn-sm"${draft.coordinates.length < 2 ? ' disabled' : ''}>${escape(t('Save route'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-trade-route="cancel">${escape(t('Cancel'))}</button>
            </div>
          </fieldset></form>` : `<ul class="trade-route-list">
          ${routes.map(route => `<li><strong>${escape(route.title)}</strong>
            ${route.notes ? `<p>${escape(route.notes)}</p>` : ''}
            <div class="trade-route-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-trade-route="edit" data-route-id="${escape(route.id)}"${busy ? ' disabled' : ''}>${escape(t('Edit route'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-trade-route="delete" data-route-id="${escape(route.id)}"${busy ? ' disabled' : ''}>${escape(t('Delete route'))}</button>
            </div></li>`).join('')}
          </ul>`
        }
        <p role="status" data-trade-route-status>${escape(message)}</p>`;
    }

    function refresh() { paint(); redraw(); }

    async function open(worldId) {
      if (world === worldId) {
        if (draft && !busy) state.mapPickHandler = pick;
        refresh();
        return;
      }
      close();
      world = worldId;
      const held = token;
      busy = true;
      refresh();
      try {
        const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/lore_overrides`);
        const data = await response.json();
        if (held !== token || state.activeWorldId !== worldId) return;
        if (!response.ok) throw new Error(data.error || t('The canon edits could not be read'));
        routes = data.overrides?.trade?.drawn_routes || [];
      } catch (error) {
        if (held === token) message = error.message;
      } finally {
        if (held === token) { busy = false; refresh(); }
      }
    }

    function close() {
      token++;
      stopPicking();
      world = null;
      routes = [];
      draft = null;
      selected = null;
      message = '';
      busy = false;
    }

    function choose(index) {
      if (!draft || busy) return;
      selected = index;
      moving = false;
      refresh();
    }

    function pick({lat, lon}) {
      if (!draft || busy || world !== state.activeWorldId) return;
      const point = [lon, lat];
      if (moving && selected != null) {
        draft.coordinates[selected] = point;
        moving = false;
      } else if (draft.coordinates.length < MAX_POINTS) {
        draft.coordinates.push(point);
        selected = draft.coordinates.length - 1;
      } else {
        message = t('A trade route needs between 2 and {count} points.', { count: MAX_POINTS });
      }
      refresh();
    }

    function start(route) {
      draft = route ? JSON.parse(JSON.stringify(route)) : {
        id: `trade_${globalThis.crypto.randomUUID()}`, title: '', notes: '', coordinates: [],
      };
      selected = null;
      message = '';
      state.mapPickHandler = pick;
      refresh();
      host.querySelector('[name="title"]')?.focus();
    }

    function cancel() {
      draft = null;
      selected = null;
      stopPicking();
      refresh();
      host.querySelector('[data-trade-route="draw"]')?.focus();
    }

    async function save(id, replacement) {
      if (busy || !world) return;
      const worldId = world;
      const held = token;
      const before = routes.find(route => route.id === id);
      const Helpers = globalThis.AtlasHelpers;
      busy = true;
      message = t('Saving…');
      refresh();
      try {
        const result = await Helpers.updateLoreOverrides({ fetch, label: t('Trade routes') }, worldId, overrides => {
          const trade = overrides.trade || (overrides.trade = {});
          const current = trade.drawn_routes || [];
          if (JSON.stringify(current.find(route => route.id === id)) !== JSON.stringify(before)) {
            throw new Error(t('This trade route changed elsewhere. Reopen the trade tool to read it again.'));
          }
          trade.drawn_routes = replacement
            ? (before ? current.map(route => route.id === id ? replacement : route) : [...current, replacement])
            : current.filter(route => route.id !== id);
        });
        if (held !== token || state.activeWorldId !== worldId) return;
        Helpers.adoptLoreOverrides(state, worldId, result);
        Helpers.adoptWorldLore(state.activeWorldData, result);
        host.ownerDocument.dispatchEvent(new Event('cartovox:lore-overlay-stale'));
        routes = result.overrides?.trade?.drawn_routes || [];
        draft = null;
        selected = null;
        stopPicking();
        message = replacement ? t('Trade route saved.') : t('Trade route deleted.');
      } catch (error) {
        if (held === token) message = error.message;
      } finally {
        if (held === token) { busy = false; refresh(); }
      }
    }

    host.addEventListener('input', event => {
      const {name, value} = event.target;
      if (draft && (name === 'title' || name === 'notes')) draft[name] = value;
    });
    host.addEventListener('change', event => {
      if (event.target.name === 'point') {
        choose(event.target.value === '' ? null : Number(event.target.value));
        host.querySelector('[name="point"]')?.focus();
      }
    });
    host.addEventListener('submit', event => {
      event.preventDefault();
      if (draft) void save(draft.id, JSON.parse(JSON.stringify(draft)));
    });
    host.addEventListener('click', async event => {
      const button = event.target.closest('[data-trade-route]');
      if (!button) return;
      const route = routes.find(row => row.id === button.dataset.routeId);
      switch (button.dataset.tradeRoute) {
        case 'draw': start(); break;
        case 'edit': if (route) start(route); break;
        case 'cancel': cancel(); break;
        case 'move':
          moving = !moving;
          state.mapPickHandler = pick;
          refresh();
          host.querySelector('[data-trade-route="move"]')?.focus();
          break;
        case 'remove-point':
          draft.coordinates.splice(selected, 1);
          choose(null);
          host.querySelector('[name="point"]')?.focus();
          break;
        case 'delete':
          if (route && await confirm({
            title: t('Delete the route “{name}”?', { name: route.title }), confirmLabel: t('Delete route'),
          })) await save(route.id, null);
          break;
      }
    });

    function layer() {
      return {
        lines: [...routes.filter(route => route.id !== draft?.id), ...(draft ? [draft] : [])],
        editing: draft,
        selected,
      };
    }

    return { open, close, pause: stopPicking, choose, pick, layer, render: refresh, isDrawing: () => Boolean(draft && !busy) };
  }

  return { create };
}));
