/* A directly reachable shelf of named views, stored with the active world. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapSavedViews = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({document: doc, state, fetch: request, capture, restore, escapeHtml: escape, interactionState,
    preview: ownPreview = () => null, caption: ownCaption = () => null}) {
    const node = id => doc.getElementById(id);
    const listeners = [];
    let world = null, data = null, busy = false, generation = 0, renaming = null, deleting = null;
    let initialized = false;
    const dialog = () => node('saved-map-views');
    function disable(id, value) {
      const target = node(id);
      if (interactionState?.setDisabled) interactionState.setDisabled(target, value,
        busy ? 'Wait for saved views to finish loading or saving.' : 'Open a saved world and load its views first.');
      else target.disabled = value;
    }
    function status(message) { node('saved-map-status').textContent = message; }
    function current(token) { return token === generation && world === state.activeWorldId && dialog().open; }
    function viewDetails(view) {
      const projection = view.map?.projection || view.presentation?.projection;
      const choice = Array.from(node('map-projection-select')?.options || [])
        .find(option => option.value === projection);
      const zoom = Math.round((view.map || view.camera).zoom * 100) + '%';
      return [view.layer_title, choice?.textContent || projection, zoom].filter(Boolean).join(' · ');
    }
    function render() {
      disable('saved-map-save', busy || !data);
      disable('saved-map-name', busy || !data);
      disable('saved-map-reload', busy || !world);
      node('saved-map-save').textContent = renaming ? t('Save name') : t('Save as new');
      node('saved-map-cancel').hidden = !renaming;
      node('saved-map-list').innerHTML = (data?.views || []).map(view => `
        <article class="saved-map-entry" data-saved-view="${escape(view.id)}">
          <button type="button" class="saved-map-open" data-view-action="open" ${busy ? 'disabled' : ''}>
            <svg class="icon" aria-hidden="true"><use href="#i-bookmark"/></svg>
            <span><strong>${escape(view.name)}</strong><small>${escape(viewDetails(view))}</small></span>
            <span aria-hidden="true">↗</span>
          </button>
          <div class="saved-map-entry-actions">
            ${deleting === view.id ? `<span data-i18n="Delete this view?">Delete this view?</span>
              <button type="button" class="btn btn-ghost btn-sm" data-view-action="confirm-delete" ${busy ? 'disabled' : ''} data-i18n="Delete">Delete</button>
              <button type="button" class="btn btn-ghost btn-sm" data-view-action="cancel-delete" data-i18n="Cancel">Cancel</button>` : `
              <button type="button" class="btn btn-ghost btn-sm" data-view-action="rename" ${busy ? 'disabled' : ''} data-i18n="Rename">Rename</button>
              <button type="button" class="btn btn-ghost btn-sm" data-view-action="replace" ${busy ? 'disabled' : ''} title="Replace with the map currently on screen" data-i18n="Replace" data-i18n-attrs="title">Replace</button>
              <button type="button" class="btn btn-ghost btn-sm" data-view-action="delete" ${busy ? 'disabled' : ''} data-i18n="Delete">Delete</button>`}
          </div>
        </article>`).join('') || `<p class="saved-map-empty"><span data-i18n="Keep a coastline, a kingdom, a place to begin.">Keep a coastline, a kingdom, a place to begin.</span><br><span data-i18n="Name the view on your map to find it here again.">Name the view on your map to find it here again.</span></p>`;
    }
    function cancelRename() {
      renaming = null; node('saved-map-name').value = ''; render();
    }
    async function readResponse(response) {
      const result = await response.json();
      if (!response.ok || result?.available === false || !Array.isArray(result?.views)) {
        throw new Error(globalThis.AtlasHelpers?.notOnFlatWorld?.(result)
          || result?.error || t('Could not reach saved views. Try Reload views.'));
      }
      return result;
    }
    async function reload() {
      const token = ++generation; busy = true; data = null; render(); status(t('Reading saved views…'));
      try {
        const result = await readResponse(await request(`/api/worlds/${encodeURIComponent(world)}/map-views`));
        if (!current(token)) return;
        data = result; status(result.views.length ? (result.views.length === 1 ? t('1 saved view · kept with this world') : t('{count} saved views · kept with this world', { count: result.views.length })) : t('Saved views travel with your project backup.'));
      } catch (error) { if (current(token)) status(error.message); }
      finally { if (current(token)) { busy = false; render(); } }
    }
    function syncButton() {
      const button = node('btn-map-views');
      if (!button) return;
      const isOpen = Boolean(dialog()?.open);
      button.classList?.toggle?.('is-active', isOpen);
      button.setAttribute?.('aria-expanded', String(isOpen));
    }
    /* The page behind a modal dialog is inert, so its dock button could not
       put the dialog away again: a click on the backdrop over that button
       does, as a click on the button itself would. */
    function backdropOverButton(event, button) {
      const panel = dialog();
      if (event.target !== panel || !button?.getBoundingClientRect) return false;
      const inside = (box, x, y) => box.width > 0 && x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;
      return !inside(panel.getBoundingClientRect(), event.clientX, event.clientY)
        && inside(button.getBoundingClientRect(), event.clientX, event.clientY);
    }
    async function open() {
      if (dialog()?.open) { close(); return; }
      world = state.activeWorldId; data = null; renaming = null; deleting = null;
      node('saved-map-name').value = '';
      dialog().showModal(); syncButton();
      const image = node('active-map-img');
      const preview = node('saved-map-preview');
      // A continent or region map open over the World map is what is saved.
      let previewUrl = image?.currentSrc || image?.src;
      try { previewUrl = ownPreview()?.toDataURL('image/jpeg', 0.7) || previewUrl; } catch (_error) { /* a tainted canvas keeps the World map */ }
      if (world && previewUrl) preview.src = previewUrl;
      else preview.removeAttribute('src');
      preview.hidden = !world;
      // A continent or region map names its own map and view, as its saved
      // view will be listed.
      node('saved-map-caption').textContent = ownCaption()
        || t(state.mapCatalog.find(row => row.id === state.activeLayer)?.title || 'World map');
      if (!world) { busy = false; render(); status(t('Open a saved world to keep a map view.')); return; }
      await reload();
      if (dialog().open) node('saved-map-name').focus();
    }
    function close() { generation += 1; dialog().close(); syncButton(); node('btn-map-views')?.focus(); }
    /* The world tour (web/world-tour.js): these views played in order. */
    function openTour() {
      const tours = globalThis.AtlasWorldTour;
      if (!tours || !world || busy) return;
      const views = data?.views || [];
      close();
      tours.open({document: doc, fetch: request, worldId: world, views, restore});
    }
    async function mutate(command) {
      if (busy || !data || state.activeWorldId !== world) return;
      const token = ++generation;
      busy = true; render(); status(t('Saving views…'));
      try {
        const result = await readResponse(await request(`/api/worlds/${encodeURIComponent(world)}/map-views`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...command, revision: data.revision}),
        }));
        if (!current(token)) return;
        data = result; renaming = null; deleting = null; node('saved-map-name').value = '';
        status(command.action === 'delete' ? t('View deleted. Your map is unchanged.') : t('View saved with this world.'));
      } catch (error) { if (current(token)) status(error.message); }
      finally {
        if (current(token)) {
          busy = false; render();
          const target = command.id && node('saved-map-list').querySelector(`[data-saved-view="${command.id}"] [data-view-action="open"]`);
          (target || node('saved-map-name')).focus();
        }
      }
    }
    async function save(event) {
      event.preventDefault();
      try {
        const name = node('saved-map-name').value.trim();
        if (!name) { node('saved-map-name').focus(); return; }
        await mutate(renaming ? {action: 'rename', id: renaming, name}
          : {action: 'create', view: {...capture(), name}});
      } catch (error) { status(error.message); }
    }
    async function act(event) {
      const button = event.target.closest('[data-view-action]');
      const id = button?.closest('[data-saved-view]')?.dataset.savedView;
      const view = data?.views.find(row => row.id === id);
      if (!view || busy || state.activeWorldId !== world) return;
      const action = button.dataset.viewAction;
      if (action === 'rename') {
        renaming = id; render(); node('saved-map-name').value = view.name; node('saved-map-name').focus(); return;
      }
      if (action === 'delete' || action === 'cancel-delete') {
        deleting = action === 'delete' ? id : null; render();
        node('saved-map-list').querySelector(`[data-saved-view="${id}"] [data-view-action="${deleting ? 'confirm-delete' : 'delete'}"]`)?.focus(); return;
      }
      try {
        if (action === 'confirm-delete') { await mutate({action: 'delete', id}); return; }
        if (action === 'replace') { await mutate({action: 'replace', id, view: capture()}); return; }
        const token = ++generation;
        busy = true; render(); status(t('Opening {name}…', { name: view.name }));
        try {
          await restore(view, () => current(token));
          if (current(token)) close();
        } finally { if (current(token)) { busy = false; render(); } }
      } catch (error) { if (world === state.activeWorldId && dialog().open) status(error.message); }
    }
    function listen(target, type, fn) { target.addEventListener(type, fn); listeners.push(() => target.removeEventListener(type, fn)); }
    function init() {
      if (initialized) return; initialized = true;
      listen(node('btn-map-views'), 'click', open);
      listen(node('saved-map-close'), 'click', close);
      listen(dialog(), 'cancel', event => { event.preventDefault(); close(); });
      listen(dialog(), 'close', syncButton);
      listen(dialog(), 'click', event => { if (backdropOverButton(event, node('btn-map-views'))) close(); });
      syncButton();
      listen(node('saved-map-reload'), 'click', reload);
      if (node('saved-map-tour')) listen(node('saved-map-tour'), 'click', openTour);
      listen(node('saved-map-form'), 'submit', save);
      listen(node('saved-map-cancel'), 'click', cancelRename);
      listen(node('saved-map-list'), 'click', act);
    }
    /* Show one saved view by its id, without the shelf (the command
       palette's world search finds views by name). */
    async function openSaved(id) {
      const worldId = state.activeWorldId;
      if (!worldId) return false;
      const result = await readResponse(await request(`/api/worlds/${encodeURIComponent(worldId)}/map-views`));
      const view = result.views.find(row => row.id === id);
      if (!view || state.activeWorldId !== worldId) return false;
      await restore(view, () => state.activeWorldId === worldId);
      return state.activeWorldId === worldId;
    }
    function dispose() { generation += 1; for (const remove of listeners.splice(0)) remove(); initialized = false; }
    return {init, dispose, open, openSaved};
  }
  return {create};
}));
