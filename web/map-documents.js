/* Durable Render Studio documents. Each queued save owns its world and snapshot. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasMapDocuments = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  function create(context) {
    const doc = context.document, win = context.window || globalThis;
    const schedule = context.setTimeout || setTimeout, cancel = context.clearTimeout || clearTimeout;
    // Model values are JSON data; retain immutable PNG strings without turning
    // each edit into another multi-megabyte stringify/parse allocation.
    // Parts the editor marks as shared, never-edited copies are kept as they are.
    const SHARED = Symbol.for('cartovox.shared-copy');
    function clone(value) {
      if (Array.isArray(value)) return value.map(clone);
      if (!value || typeof value !== 'object' || value[SHARED]) return value;
      const result = {};
      for (const key in value) if (Object.hasOwn(value, key)) result[key] = clone(value[key]);
      return result;
    }
    const node = id => doc.getElementById?.(id);
    const sessions = new Map(), listeners = [];
    let active = null, opening = null, generation = 0, alive = true;
    /* The save line, in the reader's language, and what it says as data:
       ``data-save-state`` (saved, pending, error or empty) and the saved
       version, which the tool's header reads (web/world-workspace.js)
       rather than the words. */
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function status(message, state = '', version = null) {
      const line = node('map-document-status');
      if (!line) return;
      line.textContent = message;
      if (line.dataset) {
        line.dataset.saveState = state;
        if (version == null) delete line.dataset.saveVersion;
        else line.dataset.saveVersion = String(version);
      }
      /* Save now offers itself only while there is something to save: a
         saved line beside an enabled Save now read as a contradiction. */
      const save = node('btn-map-document-save');
      if (save && state === 'saved') save.disabled = true;
      else if (save && (state === 'pending' || state === 'error') && active?.ready) save.disabled = false;
    }
    const scene = () => context.ownerLabel === 'scene';
    function savedLine(revision) {
      status(scene() ? t('Saved with this scene · version {version}', { version: revision })
        : t('Saved with this world · version {version}', { version: revision }), 'saved', revision);
    }
    function busy(value, reason = '') {
      for (const id of ['render-composition-controls', 'map-document-select', 'map-document-name',
        'btn-map-document-save', 'btn-map-document-copy', 'btn-map-document-restore', 'map-document-history']) {
        const control = node(id);
        if (!control) continue;
        const explain = globalThis.AtlasInteractionState?.setDisabled;
        if (explain) explain(control, value, reason);
        else control.disabled = value;
      }
      // Coming back from busy, Save now waits for an edit if all is saved.
      if (!value && active?.ready && !dirty(active) && node('btn-map-document-save')) node('btn-map-document-save').disabled = true;
    }
    function owns(session) { return alive && active === session && context.worldId() === session.world; }
    // Work started from a button says so on that button.
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
    /* Equal JSON values, whatever order their keys were written in: Python
       and the editor serialize keys differently, and only values are edits.
       Compared in place, a large map costs no text at all, and a changed one
       usually stops at the first difference. */
    function same(a, b) {
      if (a === b) return true;
      if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
      if (Array.isArray(a)) {
        if (a.length !== b.length) return false;
        for (let i = 0; i < a.length; i++) if (!same(a[i], b[i])) return false;
        return true;
      }
      let count = 0;
      for (const key in a) {
        if (!Object.hasOwn(a, key) || a[key] === undefined) continue;
        count += 1;
        if (!same(a[key], b[key])) return false;
      }
      for (const key in b) if (Object.hasOwn(b, key) && b[key] !== undefined) count -= 1;
      return count === 0;
    }
    // What the server last acknowledged, as the name and settings objects.
    const edited = session => !session.saved || session.saved.name !== session.name || !same(session.saved.settings, session.settings);
    function dirty(session) { return Boolean(session) && edited(session); }
    async function api(world, query = '', body = null) {
      const controller = typeof win.AbortController === 'function' ? new win.AbortController() : null;
      const timer = controller ? schedule(() => controller.abort(), 30000) : null;
      try {
        const options = controller ? {signal: controller.signal} : {};
        const response = body
          ? await context.fetch(`/api/worlds/${encodeURIComponent(world)}/map-documents`, {
            ...options, method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body.settings && context.packSettings
              ? {...body, settings:context.packSettings(body.settings)} : body),
          })
          : await context.fetch(`/api/worlds/${encodeURIComponent(world)}/map-documents${query}`, {...options, method: 'GET'});
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('Map documents could not be read or saved'));
        return result;
      } finally { if (timer) cancel(timer); }
    }
    function options(select, rows, selected) {
      if (!select) return;
      select.replaceChildren();
      for (const row of rows) {
        const option = doc.createElement('option');
        option.value = row.value; option.textContent = row.label; select.appendChild(option);
      }
      select.value = selected;
    }
    function controls(session) {
      if (!owns(session)) return;
      if (node('map-document-name')) node('map-document-name').value = session.name;
      options(node('map-document-select'), session.rows.map(row => ({value: row.id, label: row.name})), session.id);
      options(node('map-document-history'), [...session.history].reverse().map(row => ({
        value: String(row.revision), label: t('Version {revision} · {date}', { revision: row.revision, date: new Date(row.saved_at * 1000).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.()) }),
      })), String(session.revision));
    }
    function accept(session, document) {
      session.id = document.id; session.revision = document.revision;
      session.history = document.history; session.name = document.name;
      session.settings = clone(document.settings); session.saved = {name: session.name, settings: session.settings};
      session.rows = [...session.rows.filter(row => row.id !== session.id), {
        id: session.id, name: session.name, revision: session.revision,
      }];
    }
    function display(session) {
      if (!owns(session)) return;
      context.apply(clone(session.settings));
      controls(session); busy(false);
      if (session.revision) savedLine(session.revision);
      else status(scene() ? t('Saving this map with its scene…') : t('Saving this map with its world…'), 'pending');
    }
    function queue(session) {
      if (session.timer) cancel(session.timer);
      session.timer = schedule(() => {
        session.timer = null;
        // Keep the saved snapshot queued while the next gesture is moving.
        // Save now and closing the document still flush immediately.
        if (owns(session) && context.dragging?.()) queue(session);
        else flushSession(session);
      }, 700);
    }
    function changed() {
      if (!active?.ready || !owns(active)) return;
      active.settings = clone(context.snapshot());
      if (dirty(active)) { status(t('Changes not saved yet · saving…'), 'pending'); queue(active); }
      else if (!active.task) {
        if (active.timer) cancel(active.timer);
        active.timer = null;
        savedLine(active.revision);
      }
    }
    async function flushSession(session) {
      if (session.timer) cancel(session.timer);
      session.timer = null;
      if (session.task) {
        if (!await session.task) return false;
        return flushSession(session);
      }
      if (!dirty(session)) {
        if (owns(session)) savedLine(session.revision);
        return true;
      }
      const sent = {name: session.name, settings: session.settings}, settings = clone(session.settings), name = session.name;
      if (owns(session)) status(t('Saving map document…'), 'pending');
      session.task = (async () => {
        try {
          const result = await api(session.world, '', {id: session.id, revision: session.revision, name, settings});
          // Each edit replaces the settings object, so the same object means
          // nothing was edited while the request was in flight.
          if (session.settings === sent.settings && session.name === sent.name) {
            // Texture filenames become portable content references on the first save.
            const texturesChanged = JSON.stringify(session.settings.textures) !== JSON.stringify(result.document.settings.textures);
            accept(session, result.document);
            if (texturesChanged && owns(session)) context.textures(clone(session.settings.textures));
          } else {
            session.revision = result.document.revision; session.history = result.document.history;
            session.saved = sent; // Never acknowledge edits made while the request was in flight.
          }
          // Nothing left to save: the editor's history leads to this revision and no other.
          if (owns(session) && !dirty(session)) context.saved?.({world: session.world, id: session.id, revision: session.revision});
          if (owns(session)) {
            controls(session);
            if (dirty(session)) status(t('Saving latest map edits…'), 'pending');
            else savedLine(session.revision);
          }
          return true;
        } catch (error) {
          if (owns(session)) status(t('Map not saved: {error} Use Save a copy or Export recipe to keep your edits.', { error: error.message }), 'error');
          return false;
        } finally { session.task = null; }
      })();
      if (!await session.task) return false;
      return dirty(session) ? flushSession(session) : true;
    }
    // A failed open blocks navigation, but has no unsaved document.
    win.CartoVoxClose?.watch('maps', () => {
      const pending = [...sessions.values()].find(session => session.task || dirty(session));
      if (pending) return [scene() ? 'Map “{name}” in Scene Studio' : 'Map “{name}” in Render Studio',
        { name: pending.name }];
    }, () => Promise.all([...sessions.values()].map(flushSession)));

    async function flush() {
      if (opening) await opening;
      if (active && !active.ready) return false;
      changed();
      const results = await Promise.all([...sessions.values()].map(flushSession));
      return results.every(Boolean);
    }
    async function open(force = false, selected = null) {
      const world = context.worldId();
      if (!world || !alive) return;
      if (!force && active?.world === world) return opening;
      if (!force && active?.ready) flushSession(active);
      const version = ++generation;
      const initial = clone(context.snapshot());
      const pending = sessions.get(world);
      if (!force && pending && dirty(pending)) {
        active = pending; display(pending); status(t('Unsaved map edits recovered from this open session. Retry Save now.'), 'pending'); return;
      }
      const session = {world, id: selected || 'composition', revision: 0, name: 'My map',
        settings: initial, saved: null, ready: false, rows: [], history: [], timer: null, task: null};
      active = session; busy(true, 'Opening map documents…'); status(t('Opening map documents…'));
      opening = (async () => {
        try {
          const index = await api(world);
          if (version !== generation || !owns(session)) return;
          session.rows = index.documents;
          if (index.damaged.length) {
            throw new Error(t('A map document is damaged. Its files were preserved; restore a project backup before editing.'));
          }
          const selectedRow = index.documents.find(row => row.id === session.id);
          if (selectedRow) {
            const loaded = await api(world, `?id=${encodeURIComponent(session.id)}`);
            if (version !== generation || !owns(session)) return;
            accept(session, loaded.document);
          } else if (selected) throw new Error(t('That document is no longer available'));
          session.ready = true; sessions.set(world, session);
          display(session);
          if (session.revision) context.opened?.({world, id: session.id, revision: session.revision});
          // The first save adopts the current legacy composition. Legacy browser
          // recipes remain intact, and can be promoted with Save a copy.
          if (!session.revision) await flushSession(session);
        } catch (error) {
          if (version === generation && owns(session)) {
            session.ready = false; sessions.delete(world); busy(true, 'Choose Reopen saved to retry.');
            status(t('Map not opened: {error} Choose Reopen saved to retry.', { error: error.message }), 'error');
          }
        } finally { if (version === generation) opening = null; }
      })();
      return opening;
    }
    async function saveCopy() {
      const session = active;
      if (!session?.ready) return;
      changed();
      if (session.task) await session.task;
      if (!owns(session)) return;
      if (session.timer) cancel(session.timer);
      session.timer = null;
      const duplicate = {...session, id: win.crypto.randomUUID().replaceAll('-', ''), revision: 0,
        name: `${session.name.slice(0, 73)} (copy)`, settings: clone(context.snapshot()),
        saved: null, history: [], task: null, timer: null};
      busy(true, 'Saving copy…');
      // The copy is not the active session, so flushSession's status line
      // stays quiet for it; the button carries the wait instead.
      const success = await trackWork(() => flushSession(duplicate), {
        control: node('btn-map-document-copy'), working: 'Saving copy…',
        notice: { title: 'Still saving the copy', detail: t('A map with a lot of artwork takes a while to write beside its {owner}.', { owner: t(context.ownerLabel || 'world') }) },
      });
      if (!owns(session)) return;
      busy(false);
      if (success) {
        active = duplicate; sessions.set(duplicate.world, duplicate); display(duplicate);
      } else status(t('The copy was not saved. Your current edits remain open; retry or export a recipe.'), 'error');
    }
    async function switchDocument(identifier) {
      const session = active;
      if (!session?.ready) return;
      changed();
      if (!await flushSession(session)) { controls(session); return; }
      if (owns(session)) await open(true, identifier);
    }
    async function reopen() {
      if (active?.ready && dirty(active)) {
        if (!await context.confirm({title: t('Reopen saved map?'), description: t('Unsaved map edits will be replaced by the saved document. Save a copy first to keep them.'), confirmLabel: t('Reopen saved')})) return;
      }
      const session = active;
      if (session?.task) await session.task;
      if (session?.timer) cancel(session.timer);
      if (session) { session.timer = null; sessions.delete(session.world); }
      await open(true, session?.revision ? session.id : null);
    }
    async function restore() {
      const session = active, revision = Number(node('map-document-history')?.value);
      if (!session?.ready || !revision || revision === session.revision) return;
      changed();
      if (!await flushSession(session) || !owns(session)) return;
      busy(true, 'Restoring…');
      try {
        await trackWork(async () => {
          const result = await api(session.world, `?id=${encodeURIComponent(session.id)}&revision=${revision}`);
          if (!owns(session)) return;
          session.settings = result.document.settings;
          context.apply(clone(session.settings));
          await flushSession(session); // Restore creates a new version; later versions remain in history.
        }, {
          control: node('btn-map-document-restore'), working: 'Restoring…',
          notice: { title: t('Still restoring version {revision}', { revision }), detail: 'The saved version is read back and written as a new one; later versions stay in the history.' },
        });
      } catch (error) { if (owns(session)) status(t('Version not restored: {error}', { error: error.message }), 'error'); }
      finally { if (owns(session)) busy(false); }
    }
    function listen(target, event, handler) {
      target?.addEventListener?.(event, handler); listeners.push([target, event, handler]);
    }
    function init() {
      listen(node('map-document-name'), 'input', event => {
        if (!active?.ready || !owns(active)) return;
        active.name = event.target.value; changed();
      });
      listen(node('btn-map-document-save'), 'click', flush);
      listen(node('btn-map-document-copy'), 'click', saveCopy);
      listen(node('btn-map-document-reopen'), 'click', reopen);
      listen(node('btn-map-document-restore'), 'click', restore);
      listen(node('map-document-select'), 'change', event => switchDocument(event.target.value));
      listen(win, 'beforeunload', event => {
        if ([...sessions.values()].some(dirty)) { event.preventDefault(); event.returnValue = ''; }
      });
    }
    return {init, open, changed, flush, saveCopy, switchDocument, restore,
      /* The document on screen, as {world, id, revision}, or null while none is open. */
      current: () => (active?.ready && owns(active) ? {world: active.world, id: active.id, revision: active.revision} : null),
      dirty: () => [...sessions.values()].some(dirty),
      dispose() { alive = false; generation++; for (const session of sessions.values()) if (session.timer) cancel(session.timer);
        listeners.splice(0).forEach(([target, event, fn]) => target?.removeEventListener?.(event, fn)); },
    };
  }
  return {create};
});
