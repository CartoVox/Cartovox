/* Durable tracing sessions and portable files. The server owns recovery storage. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasTracingDrafts = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  /* The trace plus the largest picture the importer accepts, base64: the
     server's own cap (world/import_limits.py TRACING_DRAFT_BYTES). On-device
     drafts reference their picture by upload_id; portable draft files stream
     up to the full 2 GB source allowance. */
  const MAX_BYTES = 96 * 1024 * 1024 + 4 * Math.ceil(2 * 1024 * 1024 * 1024 / 3) + 2 * 1024 * 1024;
  const MAX_MB = Math.floor(MAX_BYTES / (1024 * 1024));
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
    // The trace as last downloaded with Save draft file, and why the last
    // save on this device failed.
    let keptText = '', problem = '';
    const node = name => doc.getElementById(name);
    const uuid = () => win.crypto.randomUUID().replaceAll('-', '');
    function status(message, values = {}) {
      const el = node('tracing-draft-status');
      if (el) el.textContent = t(message, values);
      const stamp = node('import-viewer-meta');
      if (stamp && el) stamp.textContent = [node('import-viewer-zoom-label')?.textContent, el.textContent].filter(Boolean).join(' · ');
    }
    /* Why a request failed, in words an author can act on. A request the
       local service never answered rejects with the browser's own "Failed
       to fetch", which says nothing about what happened or what to do. */
    function failure(kind) {
      const error = new Error(kind === 'timeout'
        ? t('saving took longer than a minute and was stopped')
        : kind === 'too-large'
          ? t('this trace is too large to keep as a draft on this device')
          : t('CartoVox’s local service did not answer'));
      error.kind = kind;
      return error;
    }
    async function api(body) {
      const controller = win.AbortController ? new win.AbortController() : null;
      const timeout = controller ? schedule(() => controller.abort(), 60000) : null;
      try {
        let text, response;
        // A string past the browser's limit is a trace too large, not a
        // service that did not answer.
        try { text = JSON.stringify(body); } catch { throw failure('too-large'); }
        try {
          response = await context.fetch('/api/tracing-drafts', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: text,
            ...(controller ? { signal: controller.signal } : {}),
          });
        } catch (error) {
          throw failure(error?.name === 'AbortError' ? 'timeout' : 'offline');
        }
        if (response.status === 413) throw failure('too-large');
        let data = null;
        try { data = await response.json(); } catch { /* an answer that is not JSON */ }
        if (!response.ok || !data) {
          const say = globalThis.AtlasInterfaceLanguage?.say;
          throw new Error((typeof say === 'function' ? say(data?.i18n?.error, data?.error) : data?.error)
            || t('Could not read or save tracing drafts'));
        }
        return data;
      } finally { if (timeout) cancel(timeout); }
    }
    function current() { return context.getDraft(false); }
    function dirty() {
      const draft = current();
      return Boolean(draft && JSON.stringify(draft) !== savedText);
    }
    /* The open trace is exactly what Save draft file last downloaded, so
       nothing would be lost if this device never keeps it. */
    function keptInFile() {
      const draft = current();
      return Boolean(draft && keptText && JSON.stringify(draft) === keptText);
    }
    function start(meta = {}) {
      if (timer) cancel(timer);
      timer = null;
      generation++;
      // Reopening the trace this store already holds continues it: what was
      // saved, and what the draft file holds, stay as they were. Taking the
      // reopened trace as saved claimed edits a failed save never kept.
      const same = Boolean(meta.id) && meta.id === id && (meta.revision || 0) === revision;
      id = meta.id || uuid(); revision = meta.revision || 0;
      if (!same) {
        savedText = revision ? JSON.stringify(current()) : '';
        keptText = '';
        problem = '';
      }
      status(revision && !dirty() ? 'Tracing draft saved on this device' : 'Saving tracing draft…');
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
          problem = '';
          status(dirty() ? 'Saving latest tracing edits…' : 'Tracing draft saved on this device');
          return true;
        } catch (error) {
          if (session !== generation) return false;
          problem = error.message;
          status(keptInFile()
            ? 'Draft not saved on this device: {message}. Your draft file has this trace; keep tracing or use the coastline.'
            : 'Draft not saved on this device: {message}. Keep tracing or use the coastline; Save draft file keeps a copy.',
          { message: error.message });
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
      const filename = `${String(draft.name || 'map').replace(/\.[^.]+$/, '').replace(/[^\w.-]+/g, '-')}.cartovox-trace.json`;
      if (draft.source_upload_id && id && revision > 0) {
        // Stream the portable draft directly from the server so large pictures
        // never need to be base64-encoded inside the browser tab's RAM.
        const url = `/api/tracing-drafts/${encodeURIComponent(id)}/file`;
        const link = doc.createElement('a');
        link.href = url;
        link.download = filename;
        link.click();
        keptText = JSON.stringify(current());
        status('Saved {file}. To continue this trace later, choose Resume tracing on the map import page, then Load draft file.',
          { file: filename });
        return true;
      }
      const blob = new win.Blob([JSON.stringify(draft)], { type: 'application/json' });
      if (blob.size > MAX_BYTES) {
        status('Draft exceeds {limit} MB. The open trace is unchanged; reduce undo history or use a smaller reference image.', { limit: MAX_MB });
        return false;
      }
      const url = win.URL.createObjectURL(blob);
      const link = doc.createElement('a');
      link.href = url;
      link.download = filename;
      link.click();
      schedule(() => win.URL.revokeObjectURL(url), 1000);
      keptText = JSON.stringify(current());
      // Say what the file is for: an author who saved one did not know where
      // to put it or what it would ever be opened with.
      status('Saved {file}. To continue this trace later, choose Resume tracing on the map import page, then Load draft file.',
        { file: link.download });
      return true;
    }
    async function restore(draft) {
      if (!await settle() && !keptInFile()) throw new Error(t('The current trace has unsaved edits. Close this list and use Save draft file or retry Save now before switching sessions'));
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
        if (file.size > MAX_BYTES) throw new Error(t('Tracing draft files must be smaller than {limit} MB', { limit: MAX_MB }));
        const uploader = context.uploadStream || win.AtlasUploadStream;
        let draft;
        if (uploader?.uploadFile && typeof file.slice === 'function' && file.size > 0) {
          const uploaded = await uploader.uploadFile(file, {
            fetch: context.fetch,
            purpose: 'tracing_draft',
            onProgress: info => { if (el) el.textContent = info.text; },
          });
          const imported = await api({ action: 'import_file', upload_id: uploaded.upload_id });
          draft = imported.draft;
        } else {
          const parsed = JSON.parse(await file.text());
          // Validate the complete portable file before changing any live editor state.
          const validated = await api({ action: 'validate', draft: parsed });
          draft = validated.draft;
        }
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
          if (row.thumbnail) {
            const picture = doc.createElement('img');
            picture.src = row.thumbnail;
            picture.alt = '';
            button.prepend(picture);
          }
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
        if (dirty() && !keptInFile()) { flush(); event.preventDefault(); event.returnValue = ''; }
      });
    }
    /* What closing the trace window or the app asks: is this trace safe?
       Saved on this device, or downloaded as a draft file since its last
       change. A save that failed is reported, never a reason to keep the
       author in the window (problem() says why). */
    async function secure() {
      return (await settle()) || keptInFile();
    }
    globalThis.CartoVoxClose?.watch('tracing', () =>
      (task || (dirty() && !keptInFile())) && 'A traced coastline in Import', secure);
    return { start, changed, flush: secure, settle, download, loadFile, openLibrary, init,
      identity: () => ({ id, revision }), dirty, keptInFile, problem: () => problem };
  }
  return { create, contents, describe, MAX_BYTES };
});
