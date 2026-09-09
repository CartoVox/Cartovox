/* Standalone scene library using the same document and artwork editor. */
let renderStudioDomain;
(async function () {
  'use strict';
  const node = id => document.getElementById(id);
  const status = message => { node('scene-status').textContent = message; };
  const state = {activeWorldId: null, mapCatalog: []};
  const token = document.querySelector('meta[name="atlas-session-token"]').content;
  const localLayers = new Set(['scene', 'objects', 'scene_grid', 'captions']);
  const endpoint = value => {
    const url = new URL(value, location.href);
    if (url.origin !== location.origin) throw Error('Scene requests must stay on this Atlas server.');
    return url.pathname.replace(/^\/api\/worlds\/(scene_[0-9a-f]{32})\//, '/api/scenes/$1/') + url.search;
  };
  async function request(url, options = {}) {
    const headers = new Headers(options.headers);
    if (options.method && options.method !== 'GET') headers.set('X-Atlas-Session', token);
    const result = await fetch(endpoint(url), {...options, headers});
    if (url === '/api/render-studio' && result.ok) {
      const catalog = await result.json();
      catalog.bases = [{id: 'full', label: 'Local scene', layers: [...localLayers], note: 'A canvas in author units.'}];
      catalog.recipes = [];
      catalog.appearance_defaults.scene.space = 'local';
      catalog.appearance_defaults.scene.canvas = 'square';
      return {ok: true, json: async () => catalog};
    }
    return result;
  }
  async function json(url, body) {
    const response = await request(url, body === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const value = await response.json();
    if (!response.ok) throw Error(value.error || 'The scene request failed');
    return value;
  }
  function confirmation(options) {
    return new Promise(resolve => {
      const dialog = node('scene-confirm');
      dialog.querySelector('h2').textContent = options.title || 'Continue?';
      dialog.querySelector('p').textContent = options.description || '';
      dialog.querySelector('[value="confirm"]').textContent = options.confirmLabel || 'Continue';
      dialog.returnValue = '';
      dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), {once: true});
      dialog.showModal();
    });
  }
  function download(blob, name) {
    const url = URL.createObjectURL(blob), link = document.createElement('a');
    link.href = url; link.download = name; document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  function hideWorldControls() {
    for (const id of ['render-base', 'render-detail', 'render-scene-space', 'render-palette',
      'render-ocean-bands', 'render-contour-interval', 'render-grid-step', 'render-scale-unit',
      'render-settlement-density']) node(id)?.closest('label')?.setAttribute('hidden', '');
    node('render-scene-space').value = 'local';
    node('render-place-select')?.closest('details')?.setAttribute('hidden', '');
    document.querySelector('.render-map-detail-help')?.setAttribute('hidden', '');
    node('render-studio-badge').textContent = 'standalone scene';
    node('render-scope-title').textContent = 'One local scene per render';
    document.querySelector('.render-scope [data-hint]').textContent = 'Create a finished scene and editable PNG layers at the chosen size. Grid distances use your chosen scene units.';
    document.querySelector('.render-layer-help').textContent = 'Choose the scene layers to include in the exported composition.';
    document.querySelector('.render-appearance > summary').textContent = 'Scene appearance';
    document.querySelector('.render-object-editor > .side-note').textContent = 'Arrange stamps, shapes, paths and painted artwork on this scene.';
    node('btn-object-background').textContent = 'Load scene background';
    node('render-recipe-status').textContent = 'Import or save a reusable local scene recipe. Save a map copy to keep another version in this project.';
    node('render-textures').hidden = true;
    node('render-textures').previousElementSibling.hidden = true;
  }
  async function openScene(scene) {
    if (renderStudioDomain && !await renderStudioDomain.flush()) throw Error('Save the current scene before switching.');
    state.activeWorldId = scene.id;
    node('scene-title').textContent = scene.name;
    node('scene-library').hidden = true; node('scene-editor').hidden = false;
    node('scene-output').hidden = true;
    node('render-studio').open = true;
    await renderStudioDomain.open(); hideWorldControls();
    status('Maps, artwork and recent versions are stored with this scene.');
  }
  async function refresh() {
    const data = await json('/api/scenes');
    for (const [key, hostId] of [['scenes', 'scene-list'], ['trash', 'scene-trash']]) {
      const host = node(hostId); host.replaceChildren();
      for (const scene of data[key]) {
        const row = document.createElement('article'); row.className = 'scene-card';
        const name = document.createElement('strong'); name.textContent = scene.name; row.append(name);
        const actions = document.createElement('div'); actions.className = 'btn-row'; row.append(actions);
        function button(label, callback) {
          const control = document.createElement('button'); control.className = 'btn btn-ghost'; control.textContent = label;
          control.addEventListener('click', async () => { control.disabled = true; try { await callback(); } catch (e) { status(e.message); } finally { control.disabled = false; } });
          actions.append(control);
        }
        if (key === 'scenes') {
          button('Open ' + scene.name, () => openScene(scene));
          button('Move to trash', async () => {
            if (!await confirmation({title: 'Move scene to trash?', description: `${scene.name} and its documents can be restored later.`, confirmLabel: 'Move to trash'})) return;
            await json(`/api/scenes/${scene.id}/trash`, {}); await refresh();
          });
        } else button('Restore ' + scene.name, async () => { await json(`/api/scenes/${scene.id}/restore`, {}); await refresh(); });
        host.append(row);
      }
      if (!data[key].length) host.textContent = key === 'scenes' ? 'No scenes yet. Create a canvas above.' : 'Scene trash is empty.';
    }
    status(data.damaged.length ? 'Some scene files could not be read. Their files were preserved.' : 'Scenes stay on this device. Export a scene backup to move them.');
  }
  try {
    // Use the authoritative editor markup without maintaining a second copy.
    const response = await fetch('/');
    if (!response.ok) throw Error('The editor could not be loaded');
    const source = new DOMParser().parseFromString(await response.text(), 'text/html');
    const editor = source.getElementById('render-studio');
    if (!editor) throw Error('The editor markup is missing');
    node('scene-editor-host').append(document.importNode(editor, true));
    renderStudioDomain = AtlasRenderStudio.create({document, state, fetch: request, url: endpoint, sceneOnly: true,
      storage: {getItem: key => localStorage.getItem('scene.' + key), setItem: (key, value) => localStorage.setItem('scene.' + key, value)},
      URL, requestConfirmation: confirmation,
      viewOutput(entry) {
        if (!entry.viewable) return;
        node('scene-output').src = `/api/scenes/${state.activeWorldId}/render-studio/view?name=${encodeURIComponent(entry.name)}`;
        node('scene-output').hidden = false;
      }});
    renderStudioDomain.init();
    node('scene-create').addEventListener('submit', async event => {
      event.preventDefault(); const button = event.submitter || node('scene-create').querySelector('button'); button.disabled = true;
      try { const result = await json('/api/scenes', {name: node('scene-name').value, canvas: node('scene-canvas').value}); await openScene(result.scene); }
      catch (e) { status(e.message); } finally { button.disabled = false; }
    });
    node('scene-back').addEventListener('click', async () => {
      try {
        if (!await renderStudioDomain.flush()) throw Error('The scene has unsaved edits. Retry saving or export a recipe.');
        state.activeWorldId = null;
        node('scene-editor').hidden = true; node('scene-library').hidden = false; await refresh();
      } catch (e) { status(e.message); }
    });
    node('scene-world-library').addEventListener('click', async event => {
      event.preventDefault();
      if (await renderStudioDomain.flush()) location.href = '/';
      else status('Save or export your scene before leaving.');
    });
    node('scene-backup').addEventListener('click', async () => {
      const identifier = state.activeWorldId;
      try {
        if (!await renderStudioDomain.flush()) throw Error('Save your scene before exporting its backup.');
        const response = await request(`/api/scenes/${identifier}/backup`);
        if (!response.ok) throw Error((await response.json()).error);
        download(await response.blob(), identifier + '.atlas-scene');
      } catch (e) { status(e.message); }
    });
    node('scene-import').addEventListener('change', async event => {
      const file = event.target.files[0]; if (!file) return;
      try {
        if (file.size > 24*1024*1024) throw Error('Scene backups must be at most 24 MiB.');
        const archive = await new Promise((resolve, reject) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result.split(',')[1]); reader.onerror = reject; reader.readAsDataURL(file); });
        const result = await json('/api/scenes/import', {archive}); await refresh(); await openScene(result.scene);
      } catch (e) { status(e.message); } finally { event.target.value = ''; }
    });
    await refresh();
  } catch (error) { status(error.message + '. Reload to retry.'); }
}());
