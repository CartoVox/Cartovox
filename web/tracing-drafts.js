/* Durable tracing sessions and portable files. The server owns recovery storage. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasTracingDrafts = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const MAX_BYTES = 96 * 1024 * 1024;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* What a draft holds, in words: the server's list rows carry these
     counts and an opened draft is counted here, so an empty draft reads as
     empty instead of as a press that did nothing. */
  function contents(draft) {
    const polygons = Array.isArray(draft?.polygons) ? draft.polygons : [];
    const detection = draft?.detection || {};
    return {
      land: polygons.filter(polygon => polygon.kind === 'land').length,
      water: polygons.filter(polygon => polygon.kind === 'water').length,
      open: Boolean(draft?.active),
      corrections: Boolean(detection.corrections_data_url),
      marks: Array.isArray(detection.samples) ? detection.samples.length : 0,
    };
  }
  function describe(counts) {
    const parts = [];
    const outlines = (counts?.land || 0) + (counts?.water || 0);
    if (outlines) {
      const values = { land: counts.land, water: counts.water };
      parts.push(outlines === 1 ? t('{land} land and {water} water outline', values)
        : t('{land} land and {water} water outlines', values));
    }
    if (counts?.open) parts.push(t('an unfinished outline'));
    if (counts?.corrections) parts.push(t('painted corrections'));
    if (counts?.marks) {
      parts.push(counts.marks === 1 ? t('1 detection mark') : t('{count} detection marks', { count: counts.marks }));
    }
    return parts.join(', ');
  }
  function create(context) {
    const doc = context.document;
    const win = context.window || globalThis;
    const schedule = context.setTimeout || setTimeout;
    const cancel = context.clearTimeout || clearTimeout;
    let id = null, revision = 0, savedText = '', timer = null, task = null, initialized = false;
    let generation = 0;
    const node = name => doc.getElementById(name);
    const uuid = () => win.crypto.randomUUID().replaceAll('-', '');
    function status(message, values = {}) {
      const el = node('tracing-draft-status');
      if (el) el.textContent = t(message, values);
    }
    async function api(body) {
      const controller = win.AbortController ? new win.AbortController() : null;
      const timeout = controller ? schedule(() => controller.abort(), 60000) : null;
      try {
        const response = await context.fetch('/api/tracing-drafts', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
          ...(controller ? { signal: controller.signal } : {}),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('Could not read or save tracing drafts'));
        return data;
      } finally { if (timeout) cancel(timeout); }
    }
    function current() { return context.getDraft(false); }
    function dirty() {
      const draft = current();
      return Boolean(draft && JSON.stringify(draft) !== savedText);
    }
    function start(meta = {}) {
      if (timer) cancel(timer);
      timer = null;
      generation++;
      id = meta.id || uuid(); revision = meta.revision || 0;
      savedText = revision ? JSON.stringify(current()) : '';
      status(revision ? 'Tracing draft saved on this device' : 'Saving tracing draft…');
      changed();
    }
    function changed() {
      if (!id || timer) return;
      timer = schedule(() => { timer = null; flush(); }, 1000);
    }
    async function flush() {
      if (timer) cancel(timer);
      timer = null;
      if (task) {
        const success = await task;
        if (!success) return false;
        return flush();
      }
      const draft = current();
      if (!draft || !id) return true;
      const text = JSON.stringify(draft);
      if (text === savedText) return true;
      const session = generation;
      status('Saving tracing draft…');
      task = (async () => {
        try {
          const data = await api({ action: 'save', id, revision,
            draft: revision ? draft : context.getDraft(true) });
          if (session !== generation) return false;
          revision = data.revision;
          savedText = text;
          status(dirty() ? 'Saving latest tracing edits…' : 'Tracing draft saved on this device');
          return true;
        } catch (error) {
          status('Draft not saved: {message}. Use Save draft file to keep a copy.', { message: error.message });
          return false;
        } finally { task = null; }
      })();
      const success = await task;
      // A stroke may finish while the preceding snapshot is being written.
      if (success && dirty()) changed();
      return success;
    }
    /* Keep flushing until nothing is left unsaved -- but not forever.
       This recursed on `dirty()` with no floor, and `flush()` has a path
       that returns true without clearing it (no draft id yet, nothing to
       write). Those two together are an unbounded async loop: the click
       that called it never returns, no error is thrown and no message is
       shown, which is indistinguishable from a dead button. A stroke
       finishing mid-save is the case this retries for, and that settles in
       one or two passes. */
    const SETTLE_PASSES = 6;
    async function settle(passes = SETTLE_PASSES) {
      if (!await flush()) return false;
      if (!dirty()) return true;
      if (passes <= 1) {
        status('This trace still has edits that would not save. Use Save draft file to keep a copy.');
        return false;
      }
      return settle(passes - 1);
    }
    function download() {
      const draft = context.getDraft(true);
      if (!draft) return false;
      const blob = new win.Blob([JSON.stringify(draft)], { type: 'application/json' });
      if (blob.size > MAX_BYTES) {
        status('Draft exceeds 96 MB. The open trace is unchanged; reduce undo history or use a smaller reference image.');
        return false;
      }
      const url = win.URL.createObjectURL(blob);
      const link = doc.createElement('a');
      link.href = url;
      link.download = `${String(draft.name || 'map').replace(/\.[^.]+$/, '').replace(/[^\w.-]+/g, '-')}.cartovox-trace.json`;
      link.click();
      schedule(() => win.URL.revokeObjectURL(url), 1000);
      return true;
    }
    async function restore(draft) {
      if (!await settle()) throw new Error(t('The current trace has unsaved edits. Close this list and use Save draft file or retry Save now before switching sessions'));
      const restored = await context.restoreDraft(draft);
      if (!restored) throw new Error(t('The reference image could not be opened; your current trace was kept'));
      node('tracing-drafts-modal')?.classList.add('hidden');
      const held = describe(contents(draft));
      const name = draft.name || t('the draft');
      status(held ? 'Opened {name}: {held}.'
        : 'Opened {name}. It has no outlines or corrections yet, so there was nothing more to bring back.', { name, held });
      return true;
    }
    async function loadFile(file) {
      if (!file) return false;
      // Reading, validating and reopening a large draft is long enough to
      // read as nothing having happened; say the file was picked up.
      const el = node('tracing-drafts-message');
      if (el) el.textContent = t('Loading {name}…', { name: file.name || t('the draft file') });
      try {
        if (file.size > MAX_BYTES) throw new Error(t('Tracing draft files must be smaller than 96 MB'));
        const parsed = JSON.parse(await file.text());
        // Validate the complete portable file before changing any live editor state.
        const { draft } = await api({ action: 'validate', draft: parsed });
        return await restore({ ...draft, id: uuid(), revision: 0 });
      } catch (error) {
        const el = node('tracing-drafts-message');
        if (el) el.textContent = t('Could not load draft: {message}. Your current trace is unchanged.', { message: error.message });
        return false;
      }
    }
    async function openLibrary() {
      node('tracing-drafts-modal')?.classList.remove('hidden');
      const list = node('tracing-drafts-list');
      const message = node('tracing-drafts-message');
      list.replaceChildren(); message.textContent = t('Loading saved tracing sessions…');
      try {
        await settle();
        const data = await api({ action: 'list' });
        message.textContent = data.damaged ? t('{count} unreadable draft file(s) were preserved. You can load a saved copy below.', { count: data.damaged })
          : data.drafts.length ? t('Choose a tracing session to continue.') : t('No saved tracing sessions yet. Start tracing a map, or load a draft file.');
        for (const row of data.drafts) {
          const button = doc.createElement('button');
          button.type = 'button'; button.className = 'btn btn-ghost tracing-draft-row';
          const held = describe(row.contents);
          button.textContent = `${row.name} · ${new Date(row.saved_at).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.())} · ${
            held || t('nothing traced or corrected yet')}`;
          button.addEventListener('click', async () => {
            button.disabled = true;
            // Say that the press landed before the read and the image decode,
            // which together are long enough on a large trace to read as
            // nothing having happened at all.
            message.textContent = t('Opening {name}…', { name: row.name });
            try {
              const opened = await restore((await api({ action: 'read', id: row.id })).draft);
              if (!opened) message.textContent = t('Could not open {name}. Your current trace is unchanged.', { name: row.name });
            } catch (error) { message.textContent = t('Could not open draft: {message}', { message: error.message }); }
            finally { button.disabled = false; }
          });
          list.append(button);
        }
      } catch (error) { message.textContent = t('Could not list drafts: {message}. You can still load a draft file.', { message: error.message }); }
    }
    function init() {
      if (initialized) return;
      initialized = true;
      doc.querySelectorAll('[data-open-tracing-drafts]').forEach(el => el.addEventListener('click', openLibrary));
      node('tracing-drafts-close')?.addEventListener('click', () => node('tracing-drafts-modal').classList.add('hidden'));
      node('tracing-draft-download')?.addEventListener('click', download);
      node('tracing-draft-retry')?.addEventListener('click', () => settle());
      node('tracing-draft-file')?.addEventListener('change', event => {
        const file = event.target.files?.[0]; event.target.value = ''; loadFile(file);
      });
      doc.addEventListener('visibilitychange', () => { if (doc.hidden) flush(); });
      win.addEventListener('beforeunload', event => {
        if (dirty()) { flush(); event.preventDefault(); event.returnValue = ''; }
      });
    }
    return { start, changed, flush: settle, download, loadFile, openLibrary, init,
      identity: () => ({ id, revision }), dirty };
  }
  return { create, contents, describe, MAX_BYTES };
});
