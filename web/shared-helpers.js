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
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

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

  /* One date for a world's year: the Weather year's step, the Sky window's
     day and the Satellite look's season follow one another. A surface whose
     date the author moves tells the others (`cartovox:world-date`, detail
     {worldId, day, source}), and one that opens later starts at the last
     date told. Days are days of the world's year; a surface with whole
     steps takes the one nearest round the year (`nearestDay`). */
  const WORLD_DATE_EVENT = 'cartovox:world-date';
  let worldDate = null;
  function shareWorldDate(doc, worldId, day, source) {
    const value = Number(day);
    if (!worldId || !Number.isFinite(value)) return;
    worldDate = { worldId, day: value, source };
    const Event = globalThis.CustomEvent;
    if (typeof doc?.dispatchEvent !== 'function' || typeof Event !== 'function') return;
    doc.dispatchEvent(new Event(WORLD_DATE_EVENT, { detail: { ...worldDate } }));
  }
  function sharedWorldDate(worldId) {
    return worldDate && worldDate.worldId === worldId ? worldDate.day : null;
  }
  function nearestDay(days, day, yearDays) {
    const year = Number(yearDays) > 0 ? Number(yearDays) : 365.25;
    let best = -1;
    let gap = Infinity;
    (days || []).forEach((candidate, index) => {
      if (!Number.isFinite(Number(candidate))) return;
      const apart = Math.abs(((Number(candidate) - day) % year + year * 1.5) % year - year / 2);
      if (apart < gap) { gap = apart; best = index; }
    });
    return best;
  }

  // Keep a control's icon and marked label through busy/reset transitions.
  // The message key must follow the label so later language changes work.
  function setControlLabel(control, key, text = key) {
    if (!control) return;
    const label = control.querySelector?.('[data-i18n]') || control;
    if (label.dataset) label.dataset.i18n = key;
    label.textContent = text;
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

  let jsonBodySequence = 0;
  function jsonRequestBody(value) {
    // Large base64 imports otherwise exist as both a huge JS JSON string
    // and fetch's encoded body. Keep normal requests as strings. For large
    // strings, serialize the envelope once and encode bounded JSON fragments
    // into a Blob; the server receives exactly the same JSON values.
    let text, strings, prefix, collision;
    do {
      prefix = `\u0000cartovox-body-${++jsonBodySequence}-`;
      strings = [];
      collision = false;
      text = JSON.stringify(value, (key, item) => {
        if (key.includes(prefix) || typeof item === 'string' && item.includes(prefix)) collision = true;
        if (typeof item !== 'string' || item.length < 1024 * 1024) return item;
        const marker = `${prefix}${strings.length}\u0000`;
        strings.push({marker: JSON.stringify(marker), value: item});
        return marker;
      });
    } while (collision);
    if (!strings.length) return text;
    const parts = [];
    let cursor = 0;
    for (const item of strings) {
      const start = text.indexOf(item.marker, cursor);
      parts.push(text.slice(cursor, start), '"');
      for (let offset = 0; offset < item.value.length; offset += 65536) {
        parts.push(JSON.stringify(item.value.slice(offset, offset + 65536)).slice(1, -1));
      }
      parts.push('"');
      cursor = start + item.marker.length;
    }
    parts.push(text.slice(cursor));
    return new Blob(parts, {type: 'application/json'});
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

  /* What a downloaded file is called, by world/download_names.py's rule
     (a test keeps the two equal): a known extension is kept, any other
     name gets its content type's. [extension, content type]; a type's
     first extension is the one given, a null type is only kept. */
  const FILE_TYPES = Object.freeze([
    ['png', 'image/png'], ['jpg', 'image/jpeg'], ['jpeg', 'image/jpeg'],
    ['webp', 'image/webp'], ['gif', 'image/gif'], ['bmp', 'image/bmp'],
    ['tif', 'image/tiff'], ['tiff', 'image/tiff'], ['svg', 'image/svg+xml'],
    ['pdf', 'application/pdf'], ['json', 'application/json'],
    ['geojson', 'application/geo+json'], ['zip', 'application/zip'],
    ['cartovox', 'application/zip'], ['atlas-scene', 'application/zip'],
    ['atlas-scene-tree', 'application/zip'], ['cvxshare', 'application/zip'], ['cvxprofile', 'application/json'], ['md', 'text/markdown'],
    ['txt', 'text/plain'], ['gpl', 'text/plain'], ['csv', 'text/csv'], ['tsv', 'text/tab-separated-values'],
    ['html', 'text/html'], ['htm', 'text/html'],
    ['docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'],
    ['xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'],
    ['epub', 'application/epub+zip'], ['rtf', 'application/rtf'], ['opml', 'text/x-opml'],
    ['kml', 'application/vnd.google-earth.kml+xml'], ['gpx', 'application/gpx+xml'],
    ['gpkg', 'application/geopackage+sqlite3'], ['mbtiles', 'application/x-sqlite3'],
    ['stl', 'model/stl'], ['glb', 'model/gltf-binary'], ['obj', 'model/obj'],
    ['npz', null], ['dd2vtt', null], ['mod', null], ['cvxstyle', null], ['mp4', 'video/mp4'], ['webm', 'video/webm'],
  ].map(row => Object.freeze(row)));
  const TYPE_ALIASES = Object.freeze({
    'application/x-zip-compressed': 'application/zip', 'application/x-zip': 'application/zip',
    'image/jpg': 'image/jpeg', 'image/pjpeg': 'image/jpeg', 'image/x-png': 'image/png',
    'image/x-ms-bmp': 'image/bmp', 'text/x-markdown': 'text/markdown',
    'application/geojson': 'application/geo+json', 'application/vnd.geo+json': 'application/geo+json',
    'application/x-pdf': 'application/pdf', 'application/sla': 'model/stl',
  });
  const KNOWN_EXTENSIONS = new Set(FILE_TYPES.map(([extension]) => extension));

  function fileExtension(name) {
    const base = String(name || '').split(/[\\/]/).pop();
    const dot = base.lastIndexOf('.');
    const extension = base.slice(dot + 1).toLowerCase();
    if (dot < 0 || !base.slice(0, dot).replace(/[ .]+/g, '')
        || !/^[a-z0-9][a-z0-9-]{0,19}$/.test(extension)) return null;
    return KNOWN_EXTENSIONS.has(extension) ? extension : null;
  }

  function extensionFor(type) {
    const plain = String(type || '').split(';')[0].trim().toLowerCase();
    const kind = TYPE_ALIASES[plain] || plain;
    return (kind && FILE_TYPES.find(row => row[1] === kind)?.[0]) || null;
  }

  function downloadName(name, type, fallback = 'download') {
    let named = safeFilename(String(name || '').split(/[\\/]/).pop()
      .replace(/[\u0000-\u001f\u007f-\u009f]+/g, '')).replace(/\s+/g, ' ')
      .replace(/^[ .]+|[ .]+$/g, '') || fallback;
    if (!fileExtension(named)) {
      const extension = extensionFor(type);
      if (extension) named = `${named}.${extension}`;
    }
    return named;
  }

  /* Save a blob from this window under a file name, which gets the
     extension the blob's type needs when it has none. The link is attached
     to the page for the click unless `attach` is false; the object URL is
     revoked a second later rather than at once, because the save may still
     be reading it after click() returns. */
  function saveBlob(blob, filename, options = {}) {
    const doc = options.document || globalThis.document;
    const urls = options.URL || globalThis.URL;
    const url = urls.createObjectURL(blob);
    const link = doc.createElement('a');
    link.href = url;
    link.download = downloadName(filename, blob?.type);
    if (options.attach !== false) doc.body.append(link);
    link.click();
    if (options.attach !== false) link.remove();
    setTimeout(() => urls.revokeObjectURL(url), options.revokeAfterMs ?? 1000);
    return url;
  }

  /* The author's lore overrides are one document that a dozen editors save
     whole: the Lore editor and the panels that save through it, the lore
     catalogue, the describe sheets, the evidence notes. Each save names the
     revision it read, and the server answers 409 with the current document
     and revision when another window or editor saved first; nothing is
     written. The helpers below put the author's own change back on top of
     that document and save again, and give up with a plain message when
     both changed the same entry. */
  function sameJson(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (Array.isArray(a)) return a.length === b.length && a.every((value, i) => sameJson(value, b[i]));
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length
      && keys.every(key => Object.prototype.hasOwnProperty.call(b, key) && sameJson(a[key], b[key]));
  }

  const isRecord = value => value !== null && typeof value === 'object' && !Array.isArray(value);

  /* Three-way merge of plain JSON: what this editor read (`base`), what it
     wants (`mine`) and what was saved since (`theirs`). Entries only one side
     changed take that side; records merge entry by entry; lists both sides
     only appended to (timeline events, story hooks) keep both. The paths both
     sides changed differently go to `conflicts`, and keep `theirs`. */
  function mergeEdits(base, mine, theirs, conflicts = [], path = []) {
    if (sameJson(mine, base)) return theirs;
    if (sameJson(theirs, base) || sameJson(mine, theirs)) return mine;
    if (isRecord(mine) && isRecord(theirs)) {
      const from = isRecord(base) ? base : {};
      const out = {};
      for (const key of new Set([...Object.keys(theirs), ...Object.keys(mine)])) {
        const value = mergeEdits(from[key], mine[key], theirs[key], conflicts, [...path, key]);
        if (value !== undefined) out[key] = value;
      }
      return out;
    }
    if (Array.isArray(base) && Array.isArray(mine) && Array.isArray(theirs)
        && sameJson(mine.slice(0, base.length), base) && sameJson(theirs.slice(0, base.length), base)) {
      return [...theirs, ...mine.slice(base.length)];
    }
    conflicts.push(path);
    return theirs;
  }

  /* What a part of the overrides is called on the page, for the message. */
  const LORE_SECTIONS = Object.freeze({
    renames: 'names', realms: 'realms', cultures: 'cultures', religions: 'faiths',
    trade: 'trade', places_of_power: 'places of power', settlements: 'settlements',
    presentation: 'political detail', timeline: 'timeline', story_hooks: 'story hooks',
    notes: 'notes', note_meta: 'notes', diplomacy: 'relations between realms',
    provinces: 'provinces', regiments: 'armies', markets: 'markets and currency',
    lineages: 'lineages',
  });

  class LoreConflict extends Error {
    constructor(conflicts, current) {
      const parts = [...new Set(conflicts.map(path => LORE_SECTIONS[path[0]] || 'lore'))];
      super(`Not saved: another window or editor has changed the same ${parts.join(', ')} `
        + 'since this one last read the lore. Your edit is kept here; reload the latest '
        + 'lore to see the other change, then make yours again.');
      this.name = 'LoreConflict';
      this.conflicts = conflicts;
      this.current = current;
    }
  }

  /* Merge for the editors that hold a working copy: rebuild `mine` on top of
     what is saved now, or throw LoreConflict. */
  function rebaseLore(base, mine) {
    return current => {
      const conflicts = [];
      const merged = mergeEdits(cloneJson(base), cloneJson(mine), current, conflicts);
      if (conflicts.length) throw new LoreConflict(conflicts, current);
      return merged;
    };
  }

  /* Save the whole overrides document made from `revision`, through the
     module's own `transport.fetch`. On a 409 the author's change is rebuilt
     on the saved document by `rebase(current)` (null leaves it unsaved) and
     tried again with that revision. The answer is the server's, plus
     `replaced` (the document this save replaced, which is what an Undo of it
     puts back) and `merged` (another save was there first). */
  async function saveLoreOverrides(transport, worldId, revision, overrides, rebase, base = null) {
    // The plain alias keeps this call visible to world/endpoint_contract.py.
    const request = transport.fetch;
    let attempt = { revision, overrides, replaced: base, merged: false };
    for (let tries = 0; tries < 4; tries += 1) {
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/lore_overrides`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ overrides: attempt.overrides, revision: attempt.revision }),
      });
      const result = await response.json();
      if (response.ok) return { ...result, replaced: attempt.replaced, merged: attempt.merged };
      if (response.status !== 409 || !result.conflict) {
        throw new Error(result.error || t('The canon edit could not be saved'));
      }
      const current = result.conflict.overrides || {};
      const next = await rebase(cloneJson(current));
      if (next == null) return null;
      attempt = { revision: result.conflict.revision, overrides: next, replaced: current, merged: true };
    }
    throw new Error(t('Not saved: the lore kept changing in another window while this was saving. Try again.'));
  }

  /* Read the overrides, apply one change to them and save, putting the change
     back on top whenever another save lands first. `change(overrides)` edits
     or returns the document, or returns null to save nothing. */
  async function updateLoreOverrides(transport, worldId, change) {
    const request = transport.fetch;
    const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/lore_overrides`);
    const held = await response.json();
    if (!response.ok) throw new Error(held.error || t('The canon edits could not be read'));
    const apply = async current => {
      const result = await change(current);
      return result === undefined ? current : result;
    };
    const first = await apply(cloneJson(held.overrides || {}));
    if (first == null) return null;
    const result = await saveLoreOverrides(transport, worldId, held.revision, first, apply, held.overrides || {});
    // Saves made outside the Lore editor (a description, a note filed from a
    // page, a reading kept from the map) are told to it, so its Undo can take
    // them back like its own (lore-editor.js).
    const page = typeof globalThis !== 'undefined' ? globalThis.document : null;
    if (result && page?.dispatchEvent && typeof globalThis.CustomEvent === 'function') {
      page.dispatchEvent(new globalThis.CustomEvent('cartovox:lore-saved', { detail: {
        worldId, label: transport.label || '', overrides: result.overrides, replaced: result.replaced } }));
    }
    return result;
  }

  /* Hold a saved answer as the copy the editors work on, with the revision
     their next save names. Another world's answer changes nothing. */
  function adoptLoreOverrides(target, worldId, answer) {
    // A save that renamed the world can move its folder while it is in
    // flight (web/world-folder.js): the answer is still this world's.
    const folders = typeof globalThis !== 'undefined' ? globalThis.AtlasWorldFolder : null;
    const current = (folders?.current && folders.current(worldId)) || worldId;
    if (!target || !answer?.overrides || target.activeWorldId !== current) return false;
    target.loreOverrides = cloneJson(answer.overrides);
    target.loreSaved = { world: current, revision: answer.revision, overrides: cloneJson(answer.overrides) };
    return true;
  }

  /* The lore the world record leaves out until a page needs it (the markets
     and the trade; world/manager.py DEFERRED_LORE), joined into the open
     world's lore. Every caller for one record waits on the same request;
     a record that left nothing out answers at once. */
  const loreDetailRequests = new WeakMap();
  function loreDetail(target, transport) {
    const world = target?.activeWorldData;
    if (!world?.lore || !world.lore_deferred?.length) return Promise.resolve(world?.lore || null);
    if (!loreDetailRequests.has(world)) {
      const request = (async () => {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(world.id)}/lore-detail`);
        const answer = await response.json();
        if (!response.ok) throw new Error(answer.error || t('The world’s markets and trade could not be read'));
        // A save may have sent some of these sections meanwhile (adoptWorldLore):
        // only the ones still left out are taken from this read.
        for (const key of world.lore_deferred || []) {
          if (answer.lore && key in answer.lore) world.lore[key] = answer.lore[key];
        }
        delete world.lore_deferred;
        return world.lore;
      })();
      loreDetailRequests.set(world, request);
      request.catch(() => loreDetailRequests.delete(world));
    }
    return loreDetailRequests.get(world);
  }

  /* The name registry's records, which the world record leaves out (1 MB
     at Sketch; world/manager.py get_world names it `name_registry_deferred`).
     The rename and meaning flows and the naming pages read them through
     here: the first asks GET names once and the registry joins the open
     world's summary; every other caller for that record waits on the same
     request. A record that sent them answers at once. */
  const nameRegistryRequests = new WeakMap();
  function nameRegistry(target, transport) {
    const world = target?.activeWorldData;
    if (!world?.name_registry_deferred) {
      return Promise.resolve(world?.summary?.name_registry || world?.name_registry || {});
    }
    if (!nameRegistryRequests.has(world)) {
      const request = (async () => {
        const response = await transport.fetch(`/api/worlds/${encodeURIComponent(world.id)}/names`);
        const answer = await response.json();
        if (!response.ok) throw new Error(answer.error || t('The world’s names could not be read'));
        world.summary = { ...(world.summary || {}), name_registry: answer.registry || {} };
        delete world.name_registry_deferred;
        return world.summary.name_registry;
      })();
      nameRegistryRequests.set(world, request);
      request.catch(() => nameRegistryRequests.delete(world));
    }
    return nameRegistryRequests.get(world);
  }

  /* Take what a save changed in the lore. A save answers with the sections
     it changed (`lore_changes`: the ones to replace, the ones that went;
     world/manager.py lore_changes) rather than the whole lore. A section
     the record left out and the save sent is held now, so the lore-detail
     read does not wait for it. */
  function adoptWorldLore(world, answer) {
    const changes = answer?.lore_changes;
    if (!world || !changes) return;
    const lore = world.lore = world.lore || {};
    for (const key of changes.removed || []) delete lore[key];
    Object.assign(lore, changes.set || {});
    if (!world.lore_deferred) return;
    world.lore_deferred = world.lore_deferred.filter(key => !(key in (changes.set || {})));
    if (!world.lore_deferred.length) delete world.lore_deferred;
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

  /* Redraw without losing the keyboard's place. A panel that builds its
     controls afresh (innerHTML) throws away the one with the focus, and the
     focus falls to the page. keepFocus remembers that control by its id,
     name, label and data-* keys -- or, for a control with none, its words --
     and where it stood, then puts the focus on its twin in the redrawn
     panel: the control of the same kind sharing the most of those keys (a
     key that says a state, Show or Hide, may change), the nearest such one
     when several tie; a box keeps its place in its text, as Describe
     everything does for its own redraws. A control the redraw kept gets the
     focus back if disabling it dropped the focus meanwhile; after a redraw
     that leaves the focus somewhere, nothing is moved.
     `scope` is the panel (or the document) the redraw replaces; `redraw` may
     return a promise, and the focus comes back when it settles. */
  const FOCUS_KEYS = new Set(['id', 'name', 'aria-label', 'href']);
  // What kind of control it is: these must agree, and never match alone.
  const FOCUS_KINDS = ['type', 'role'];
  // Written onto a control by the hint, disabled-reason and busy layers, so
  // the old control has them and its fresh twin may not yet.
  const FOCUS_PASSING = new Set(['data-tip', 'data-disabled-reason',
    'data-original-disabled-title', 'data-busy-held']);
  function focusMarks(node) {
    const marks = [...node.attributes].filter(({ name }) => !FOCUS_PASSING.has(name)
      && (FOCUS_KEYS.has(name) || name.startsWith('data-')))
      .map(({ name, value }) => [name, value]);
    // Radio buttons and checkboxes of one group differ by their value alone.
    if (/^(radio|checkbox)$/.test(node.type || '') && node.hasAttribute('value')) {
      marks.push(['value', node.getAttribute('value')]);
    }
    return marks;
  }
  function keepFocus(scope, redraw) {
    const doc = scope?.ownerDocument || scope;
    // A control disabled while it worked has already dropped the focus to
    // the page; it is the one whose twin takes it (interaction-state.js).
    const active = doc?.activeElement && doc.activeElement !== doc.body ? doc.activeElement
      : globalThis.AtlasInteractionState?.parkedFocus?.(doc);
    const focused = active && active !== doc.body && active !== scope
      && scope.contains?.(active) ? active : null;
    if (!focused) return redraw();
    const marks = focusMarks(focused);
    const words = node => String(node.textContent || '').replace(/\s+/g, ' ').trim();
    const said = words(focused);
    const peers = () => [...scope.querySelectorAll(focused.tagName)].filter(node =>
      FOCUS_KINDS.every(name => node.getAttribute(name) === focused.getAttribute(name)));
    const likeness = node => (marks.length
      ? marks.filter(([name, value]) => node.getAttribute(name) === value).length
      : Number(!focusMarks(node).length && words(node) === said));
    const place = peers().indexOf(focused);
    const twinOf = () => {
      let twin = null;
      let best = 0;
      let gap = Infinity;
      peers().forEach((node, index) => {
        const alike = likeness(node);
        const apart = Math.abs(index - place);
        if (alike > best || (alike && alike === best && apart < gap)) {
          twin = node;
          best = alike;
          gap = apart;
        }
      });
      return twin;
    };
    const caret = 'selectionStart' in focused ? {
      value: focused.value, start: focused.selectionStart, end: focused.selectionEnd,
      direction: focused.selectionDirection, scroll: focused.scrollTop,
    } : null;
    // True when `node` took the focus, or is disabled and will take it when
    // it is usable again; false when it cannot (hidden, gone).
    const take = node => {
      node.focus({ preventScroll: true });
      if (doc.activeElement === node) return true;
      if (!node.matches?.(':disabled')) return false;
      globalThis.AtlasInteractionState?.parkFocus?.(doc, node);
      return true;
    };
    const settle = () => {
      const now = doc.activeElement;
      if (now && now !== doc.body && now.isConnected) return;
      // Kept, but disabled while it worked: the control itself takes it.
      if (focused.isConnected) { take(focused); return; }
      const twin = twinOf();
      if (!twin || !take(twin) || doc.activeElement !== twin) return;
      if (caret && caret.start != null && twin.value === caret.value) {
        try {
          twin.setSelectionRange(caret.start, caret.end, caret.direction || 'none');
        } catch (_error) {
          // Boxes such as checkboxes have no caret.
        }
        twin.scrollTop = caret.scroll;
      }
    };
    const result = redraw();
    if (result && typeof result.then === 'function') return result.finally(settle);
    settle();
    return result;
  }

  /* What made a world's recorded build (world/build_history.py's
     WORLD_BUILD_KINDS, kept in world.json), and the tier it was built at.
     The Library's card and details and the World tab's build record say
     these words, through the catalog, and no others. */
  const BUILD_KINDS = Object.freeze({
    new: 'New build',
    whole_rebuild: 'Whole rebuild',
    local_rebuild: 'Local rebuild',
    update: 'Version update',
    resolution_upgrade: 'Resolution upgrade',
  });
  const BUILD_TIERS = Object.freeze({ sketch: 'Sketch', quick: 'Quick', full: 'Full' });
  /* A build said in one phrase with its time ("Rebuilt locally in 3m 10s"):
     the card, the Library's details and the World overview's record. */
  const BUILT_IN = Object.freeze({
    new: 'Built in {time}',
    whole_rebuild: 'Rebuilt in {time}',
    local_rebuild: 'Rebuilt locally in {time}',
    update: 'Updated in {time}',
    resolution_upgrade: 'Upgraded in {time}',
  });

  /* A region world's region as its Library card, the Library's Continue and
     the World overview say it (world/region_worlds.py region_facts), not
     its hidden host planet: `rows` of [term, value] for the overview and
     Continue, and `card`, the card's three short lines. `say` is the
     catalog, `unit(kind, value, digits)` the reader's units, `number` a
     grouped count. */
  const REGION_LEVELS = Object.freeze({ standard: 'Standard', high: 'High', ultra: 'Ultra' });
  const REGION_PLACES = Object.freeze([
    ['city', '{count} city', '{count} cities'],
    ['town', '{count} town', '{count} towns'],
    ['village', '{count} village', '{count} villages'],
    ['hamlet', '{count} hamlet', '{count} hamlets'],
    ['castle', '{count} castle', '{count} castles'],
  ]);
  const REGION_DIVISIONS = Object.freeze({
    barony: ['{count} barony', '{count} baronies'],
    shire: ['{count} shire', '{count} shires'],
    province: ['{count} province', '{count} provinces'],
  });
  /* The star and orbit a region world's planet was built with, where the
     author set one (world/region_worlds.py clean_orbit), in the Star &
     orbit panel's own names and units (celestial-settings.js GROUPS, read
     when said: it loads after this module). */
  const SPIN_SAID = Object.freeze({ prograde: 'Prograde', retrograde: 'Retrograde' });
  function orbitSaid(orbit, say) {
    if (!orbit || typeof orbit !== 'object') return '';
    const Celestial = typeof module !== 'undefined' && module.exports
      ? require('./celestial-settings.js') : globalThis.AtlasCelestialSettings;
    const fields = (Celestial?.GROUPS || []).find(group => group.id === 'star')?.fields || [];
    return fields.filter(field => orbit[field.name] !== undefined).map(field => {
      const raw = orbit[field.name];
      if (typeof raw !== 'number') return `${say(field.label)}: ${say(SPIN_SAID[raw] || String(raw))}`;
      const shown = Math.abs(raw) >= 100 ? localeNumber(raw, { maximumFractionDigits: 1 })
        : String(Number(raw.toFixed(4)));
      return `${say(field.label)}: ${shown}${field.unit === '°' ? '°' : field.unit ? ` ${field.unit}` : ''}`;
    }).join(' · ');
  }

  function regionFacts(facts, { say, unit, number }) {
    if (!facts) return { rows: [], card: [] };
    const counted = ([one, many], value) => say(Number(value) === 1 ? one : many,
      { count: number(Number(value) || 0) });
    const places = facts.places || {};
    const kinds = REGION_PLACES.filter(([kind]) => Number(places[kind]) > 0);
    const detail = facts.level ? say('{level} · {cell} cells', {
      level: say(REGION_LEVELS[facts.level] || facts.level), cell: unit('length-m', facts.cell_m, 0) }) : '';
    // A wild land (Create's None/wild): no towns, at most scattered hamlets.
    const wild = facts.wild ? say('Wild land, no towns') : '';
    const settled = [wild, facts.capital ? say('Capital {name}', { name: facts.capital }) : '',
      ...kinds.map(([kind, one, many]) => counted([one, many], places[kind]))].filter(Boolean);
    const divisions = facts.divisions?.count
      ? counted(REGION_DIVISIONS[facts.divisions.term] || ['{count} division', '{count} divisions'],
        facts.divisions.count) : '';
    const realms = facts.realm?.name ? [facts.realm.name] : (facts.realms || []);
    const climate = facts.climate || {};
    const feel = [climate.temperature_word, climate.rain_word].filter(Boolean)
      .map(word => say(word)).join(' · ');
    const year = climate.temp_c != null && climate.rain_mm != null
      ? say('{temperature} a year · {rain} of rain', {
        temperature: unit('temperature-c', climate.temp_c, 1), rain: unit('precipitation-mm', climate.rain_mm, 0) }) : '';
    const rows = [
      ['Area', unit('area-km2', facts.area_km2, 0)],
      ['Detail', detail],
      ['Settlements', settled.join(' · ')],
      [realms.length > 1 ? 'Realms' : realms.length || facts.wild ? 'Realm' : 'Divisions',
        facts.wild ? say('None: no realm rules wild land')
          : [realms.join(', '), divisions].filter(Boolean).join(' · ')],
      ['Rivers and lakes', facts.rivers == null && facts.lakes == null ? ''
        : `${counted(['{count} river', '{count} rivers'], facts.rivers)} · ${counted(['{count} lake', '{count} lakes'], facts.lakes)}`],
      ['Climate', [feel, year].filter(Boolean).join(' · ')],
      ['Star & orbit', orbitSaid(facts.orbit, say)],
    ].filter(([, value]) => value);
    const card = [detail,
      wild || kinds.filter(([kind]) => kind === 'town' || kind === 'village')
        .map(([kind, one, many]) => counted([one, many], places[kind])).join(' · '),
      feel].filter(Boolean);
    return { rows, card };
  }

  /* A read a flat world (experimental) has no reader for yet answers 200
     with {available: false, flat_world: true, reason} (studio_routes/
     flat_worlds.py unavailable); a refused write carries the same fields on
     its 409. The panel that asked shows this quiet line, in the reader's
     language, instead of an error; anything else gives ''. */
  function notOnFlatWorld(body) {
    if (!body || body.available !== false || body.flat_world !== true) return '';
    return globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.reason, body.reason)
      ?? body.reason ?? t('Not on flat worlds yet');
  }

  // Binary export routes can also return a JSON refusal. Older sheet
  // servers returned available:false with 200, so status alone is unsafe.
  async function binaryExport(response, fallback) {
    const type = response.headers?.get?.('Content-Type') || '';
    if (response.ok && !/[/+]json(?:;|$)/i.test(type)) return response.blob();
    const body = await response.json().catch(() => ({}));
    const reason = body?.available === false && (notOnFlatWorld(body) || body.reason);
    throw new Error(reason || globalThis.AtlasInterfaceLanguage?.say?.(body?.i18n?.error, body?.error)
      || body?.error || fallback);
  }

  /* Before a PDF, poster, cover, chart or large map is drawn: if Chinese,
     Japanese or Korean has no face on this computer, say so. The plan or
     the script-fonts route carries the shared check (world/glyph_fallback.py). */
  function tellUndrawableScripts(plan, doc) {
    const warning = globalThis.AtlasInterfaceLanguage?.say?.(plan?.i18n?.script_warning, plan?.script_warning)
      || plan?.script_warning || (plan?.warning && plan?.scripts?.length ? (
        globalThis.AtlasInterfaceLanguage?.say?.(plan?.i18n?.warning, plan.warning) || plan.warning) : '');
    if (!warning) return '';
    globalThis.AtlasInteractionState?.notify?.(doc || globalThis.document, {
      kind: 'unavailable', title: warning,
    });
    return warning;
  }
  async function warnUndrawableScripts(worldId, extra, fetchFn, doc) {
    if (!worldId) return '';
    const params = new URLSearchParams();
    Object.entries(extra || {}).forEach(([key, value]) => {
      if (value) params.set(key, String(value));
    });
    const query = params.toString() ? `?${params}` : '';
    const url = `/api/worlds/${encodeURIComponent(worldId)}/export/script-fonts${query}`;
    try {
      const response = typeof fetchFn === 'function' ? await fetchFn(url)
        : await fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/script-fonts${query}`);
      const body = await response.json().catch(() => ({}));
      return tellUndrawableScripts(body, doc);
    } catch (_error) {
      return '';
    }
  }

  /* Unkept edits in the lore editor's lists of rows (provinces, armies,
     markets), which are redrawn whole when another realm is chosen or a save
     lands elsewhere. Each is kept on this computer, per world, until its
     list's own Keep. A row carries data-draft-row, its fields data-draft. */
  const ROW_DRAFTS = 'cartovox.rowDrafts.v1:';
  function rowDrafts(state) {
    const store = () => (state.activeWorldId ? globalThis.localStorage : null);
    const key = () => ROW_DRAFTS + state.activeWorldId;
    function read() {
      try { return JSON.parse(store()?.getItem(key()) || '{}') || {}; } catch (_error) { return {}; }
    }
    function write(all) {
      try {
        if (Object.keys(all).length) store()?.setItem(key(), JSON.stringify(all));
        else store()?.removeItem(key());
      } catch (_error) { /* The list still says that it is not kept yet. */ }
    }
    function put(id, value) {
      const all = read();
      if (value === undefined) delete all[id]; else all[id] = value;
      write(all);
    }
    const idOf = field => {
      const row = field.closest('[data-draft-row]')?.dataset.draftRow;
      return row ? `${row}/${field.dataset.draft}` : null;
    };
    const initial = field => (field.tagName === 'SELECT'
      ? [...field.options].find(option => option.defaultSelected)?.value : field.defaultValue);
    return {
      get: id => read()[id],
      put,
      /* A field was changed; back at its saved value it holds no draft. */
      note(field) {
        const id = field?.matches?.('[data-draft]') ? idOf(field) : null;
        if (id) put(id, field.value === initial(field) ? undefined : field.value);
      },
      /* Puts the drafts back into freshly drawn rows; says if there were any. */
      restore(container) {
        const all = read();
        let found = false;
        for (const field of container.querySelectorAll('[data-draft]')) {
          const id = idOf(field);
          if (!id || !(id in all) || all[id] === initial(field)) continue;
          field.value = all[id];
          found = true;
        }
        return found;
      },
      /* These rows were kept, or went back to the world's own. */
      forget(container) {
        const rows = [container, ...container.querySelectorAll('[data-draft-row]')]
          .map(row => row.dataset.draftRow).filter(Boolean);
        write(Object.fromEntries(Object.entries(read())
          .filter(([id]) => !rows.some(row => id.startsWith(`${row}/`)))));
      },
      clear: () => write({}),
    };
  }

  return {
    rowDrafts,
    binaryExport,
    tellUndrawableScripts,
    warnUndrawableScripts,
    regionFacts,
    notOnFlatWorld,
    PROVENANCE,
    BUILD_KINDS,
    BUILD_TIERS,
    BUILT_IN,
    trackWork,
    WORLD_DATE_EVENT,
    shareWorldDate,
    sharedWorldDate,
    nearestDay,
    setControlLabel,
    confirmThen,
    appState,
    jsonRequestBody,
    clamp,
    cloneJson,
    safeFilename,
    FILE_TYPES,
    downloadName,
    saveBlob,
    sameJson,
    mergeEdits,
    rebaseLore,
    LoreConflict,
    saveLoreOverrides,
    updateLoreOverrides,
    adoptLoreOverrides,
    loreDetail,
    nameRegistry,
    adoptWorldLore,
    keepFocus,
  };
}));
