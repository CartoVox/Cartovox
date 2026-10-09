/*
 * CartoVox shared helpers: the small functions every domain module wants.
 *
 * Each of these used to be copied into the modules that needed it -- the
 * work tracker into forty-odd files in six spellings, the confirm-then-act
 * wrapper into twelve -- and a fix to one copy was a fix to one copy. This
 * module holds the single behaviour. It loads before every page script that
 * uses it and follows the dual-loading contract: a classic script publishes
 * the frozen AtlasHelpers global, CommonJS receives the same object, so Node
 * tests run these with no window at all.
 *
 * Text escaping is not here: AtlasFormatting (formatting.js) owns it.
 */
(function attachAtlasHelpers(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasHelpers = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function helpersModule() {
  'use strict';

  /* Work the author starts and then waits on says so on the control that
     started it (interaction-state.js). Without the tracker -- Node tests, or
     a page that does not load it -- the task simply runs; a promise already
     under way is handed back as it is. The tracker marks the page document
     busy unless a module passes the document it was given, and that value is
     used as passed. Both are looked up per call: interaction-state.js loads
     after most of its users. */
  function trackWork(task, options, doc) {
    if (typeof window !== 'undefined' && window.AtlasInteractionState?.track) {
      return window.AtlasInteractionState.track(
        arguments.length > 2 ? doc : globalThis.document, task, options);
    }
    return typeof task === 'function' ? task() : task;
  }

  /* Ask through the app's own dialog, then act only on a yes. A module that
     was handed no dialog falls back to the page's requestConfirmation (the
     app.js shim over dialogs.js); with neither, as in a Node test, the action
     runs unasked. */
  function confirmThen(ask, options, action) {
    const request = ask
      || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
    if (typeof request !== 'function') { action(); return; }
    Promise.resolve(request(options)).then((ok) => { if (ok) action(); });
  }

  /* The app's shared state from app.js, or an empty object before app.js has
     run (and in Node). `state` is a top-level binding of a classic script,
     not a window property, so it is read by name. */
  function appState() {
    try { return (typeof state !== 'undefined' && state) ? state : {}; } catch (_error) { return {}; }
  }

  function clamp(value, low, high) {
    return Math.max(low, Math.min(high, value));
  }

  // A deep copy of plain data: functions, undefined and prototypes are lost.
  function cloneJson(value) {
    return JSON.parse(JSON.stringify(value));
  }

  // Characters no desktop file system accepts in a name become spaces.
  function safeFilename(name) {
    return String(name).replace(/[\\/:*?"<>|]+/g, ' ').trim();
  }

  /* Save a blob from this window under a file name. The link is attached to
     the page for the click unless `attach` is false; the object URL is
     revoked a second later rather than at once, because the save may still
     be reading it after click() returns. */
  function saveBlob(blob, filename, options = {}) {
    const doc = options.document || globalThis.document;
    const urls = options.URL || globalThis.URL;
    const url = urls.createObjectURL(blob);
    const link = doc.createElement('a');
    link.href = url;
    link.download = filename;
    if (options.attach !== false) doc.body.append(link);
    link.click();
    if (options.attach !== false) link.remove();
    setTimeout(() => urls.revokeObjectURL(url), options.revokeAfterMs ?? 1000);
    return url;
  }

  /* One vocabulary for where a fact came from, wherever the Compendium or
     the Manuscript's world reference shows it: what the simulation measured
     (or worked out from what it measured), what CartoVox suggested, and
     what the author made canon. A dossier's badges, a Compendium page's
     mark and the sentences that explain them use these words and no others
     -- the Gazetteer had said "derived", "suggested" and "canon", the
     Compendium "Generated" and "Written by you", the History "Author
     canon", for the same three things. */
  const PROVENANCE = Object.freeze({
    measured: 'Measured',
    modelled: 'Modelled',
    suggested: 'Suggested',
    canon: 'Your canon',
  });

  return {
    PROVENANCE,
    trackWork,
    confirmThen,
    appState,
    clamp,
    cloneJson,
    safeFilename,
    saveBlob,
  };
}));
