/* Private transport for the chosen candidate. Loaded only by the Shape editor. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasCandidateShape = api;
}(globalThis, function candidateShape() {
  'use strict';

  function create(fetch, session = globalThis.crypto.randomUUID(), terrain) {
    let uploaded = false;
    let revision = 0;
    let view = 0;
    let source = null;

    async function send(action, fields) {
      const body = {action, session, revision, view, ...fields};
      const current = () => revision === body.revision && view === body.view;
      try {
        const response = await fetch('/api/preview/shape', {
          method: 'POST', keepalive: action === 'close', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
        });
        const answer = await response.json();
        if (!current()) return null;
        if (!response.ok) throw new Error(answer.error);
        if (answer.cancelled) throw new Error(globalThis.AtlasInterfaceLanguage.t('Cannot apply this change. Check the map and try again.'));
        if (answer.session !== session || answer.revision !== revision || answer.view !== view
            || (action === 'read' && source !== answer.source)) return null;
        if (action === 'open') source = answer.source;
        return answer;
      } catch (error) {
        if (!current()) return null;
        throw error;
      }
    }

    return {
      async open(recipe, history, rivers, previous_grid) {
        revision += 1;
        view = 0;
        source = null;
        try {
          const result = await send('open', {recipe, history, rivers, previous_grid,
            ...(terrain && !uploaded ? {terrain_import: terrain} : {})});
          if (result) uploaded = true;
          return result;
        } catch (error) {
          // A failed replay or a cache eviction may have released the sheet.
          uploaded = false;
          throw error;
        }
      },
      // Several tile and page requests can belong to one visible extent.
      changeView() { view += 1; },
      read(query) {
        return source ? send('read', {source, query}) : Promise.resolve(null);
      },
      close() {
        revision += 1;
        source = null;
        return send('close', {});
      },
    };
  }

  return {create};
}));
