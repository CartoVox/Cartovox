/* Disk-backed drawings, editable snapshots, and visible recovery controls. */
(function(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasDrafts = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  const IDENTITY_KEY = 'cartovox.worldCanvasDraft.identity';
  const fill = (key, values = {}) => String(key).replace(/\{(\w+)\}/g, (match, word) => (word in values ? String(values[word]) : match));
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ?? fill(key, values);
  function create(environment) {
    const {actions, context, doc, node, state, storage, win} = environment;
    if (!context.durableDrafts) return {flushDraft: async () => true};
    const uuid = () => win.crypto.randomUUID().replaceAll('-', '');
    let id = uuid(), revision = 0, name = 'Untitled drawing';
    let desired = null, savedText = null, task = null, ready = null, recovering = false;
    let initialized = false, conflict = false, snapshotStrokes = 0;
    try {
      const held = JSON.parse(storage?.getItem?.(IDENTITY_KEY) || 'null');
      if (/^[a-f0-9]{32}$/.test(held?.id) && Number.isInteger(held?.revision)) {
        id = held.id; revision = held.revision; name = held.name || name;
      }
    } catch (_) { /* Legacy drafts are migrated on their first save. */ }
    // `message` is the English (the short badge is chosen from it); `said`
    // is the same words in the reader's language.
    function statusText(message, said = message) {
      const el = node('world-canvas-save-status');
      if (el) {
        el.title = said;
        const failure = node('wc-recovery');
        if (failure && /not saved|could not|still saving/i.test(message)) failure.hidden = false;
        el.textContent = /not saved|could not|still saving/i.test(message)
          ? t('Draft not saved. Open Drawings & drafts.')
          : message.startsWith('Saving') ? t('Saving drawing…')
          : message.startsWith('Editable copy saved') ? t('Editable copy saved')
          : message.startsWith('Draft saved') ? t('Draft saved {time}', {time: new Date().toLocaleTimeString(globalThis.AtlasInterfaceLanguage?.locale?.(), {hour:'2-digit', minute:'2-digit', second:'2-digit'})})
          : message.startsWith('Opened') ? t('Drawing restored') : '';
      }
      const note = node('drawing-drafts-status');
      if (note) note.textContent = said;
    }
    function status(key, values = {}) { statusText(fill(key, values), t(key, values)); }
    function remember() {
      try { storage?.setItem?.(IDENTITY_KEY, JSON.stringify({id, revision, name})); }
      catch (_) { /* Disk recovery does not rely on this cache. */ }
    }
    function forkOpenDrawing() {
      id = uuid(); revision = 0; savedText = null; conflict = false; remember();
    }
    async function api(body) {
      const controller = win.AbortController ? new win.AbortController() : null;
      const timeout = controller ? environment.schedule(() => controller.abort(), 60000) : null;
      try {
        const response = await context.fetch('/api/drawing-drafts', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
          ...(controller ? {signal: controller.signal} : {}),
        });
        const data = await response.json();
        if (!response.ok || data.error) {
          const error = new Error(data.error || t('Could not save the drawing'));
          error.conflict = response.status === 409;
          error.missing = response.status === 404;
          throw error;
        }
        return data;
      } finally { if (timeout) environment.cancel(timeout); }
    }
    // One failed read must not decide which drawing an author gets back.
    async function retried(body) {
      for (let attempt = 1; ; attempt += 1) {
        try { return await api(body); }
        catch (error) { if (error.conflict || error.missing || attempt >= 3) throw error; }
      }
    }
    async function readDraft(draftId) {
      try { return (await retried({action: 'read', id: draftId})).draft; }
      catch (error) { if (error.missing) return null; throw error; }
    }
    function dirty() { return desired !== null && desired !== savedText; }
    async function flush() {
      if (ready && !recovering) await ready;
      while (task) { if (!await task) return false; }
      if (conflict) {
        status('Draft not saved: another version is already on disk. Save a copy or download a draft backup to keep these edits.');
        return false;
      }
      if (!dirty()) return true;
      const text = desired, saveId = id;
      status('Saving drawing draft…');
      task = (async () => {
        try {
          let data;
          try { data = await api({action: 'save', id: saveId, revision, name, kind: 'draft', text}); }
          catch (error) {
            // Deleted on disk since it was opened: nothing newer exists there.
            if (!error.missing || saveId !== id) throw error;
            revision = 0;
            data = await api({action: 'save', id: saveId, revision, name, kind: 'draft', text});
          }
          revision = data.revision; savedText = text; conflict = false; remember();
          const warning = node('wc-recovery');
          if (warning) warning.hidden = true;
          status('Draft saved in Drawings & drafts');
          return true;
        } catch (error) {
          conflict = Boolean(error.conflict);
          status('Draft not saved on disk: {message}. Keep this canvas open; save a copy or download a draft backup.', {message: error.message});
          context.notifySaveFailure?.(error.message + ' Keep the canvas open, or download an editable draft backup from Drawings & drafts.');
          return false;
        } finally { task = null; }
      })();
      return task;
    }
    function durableChanged(text) {
      if (!text) return;
      desired = text;
      snapshotStrokes = state.strokes;
      // Autosaves serialize at the canvas's existing debounce; flush errors
      // are visible and never become an unhandled promise rejection.
      if (!recovering) void flush();
    }
    win.CartoVoxClose?.watch('canvas', () => {
      if (actions.hasPendingLabelEdits()) return 'An unfinished name in Draw';
      if (actions.exportPending()) return 'A drawing export in Draw';
      if (actions.tracePending()) return 'A trace in Draw';
      const changed = state.field && state.strokes !== snapshotStrokes;
      return (changed || state.draftTimer || task || dirty()) && 'A drawing in Draw';
    }, async manual => {
      if (manual && actions.hasPendingLabelEdits()) actions.saveLabel();
      await actions.flushBeforeClose();
    });

    async function flushDraft() {
      if (ready) await ready;
      if (state.field && (actions.hasDraft() || state.strokes || state.trace
          || ['activeRiver', 'activeOutline', 'activeRealm', 'activeRoad', 'activeRange', 'activeRegion'].some(key => state[key]))) {
        actions.saveDraft();
      }
      for (let pass = 0; pass < 6; pass++) {
        if (!await flush()) return false;
        if (!dirty()) return true;
      }
      status('Latest edits are still saving. Keep the canvas open and retry Save draft.');
      return false;
    }
    async function restore(row, recoverHistory = false) {
      const text = row.text;
      if (!actions.restoreDraft(text)) throw Error(t('The saved drawing is unreadable. Your open drawing was kept.'));
      const loadId = ++environment.session.traceLoadId;
      const draftLoadId = environment.session.draftLoadId;
      const currentRestore = () => loadId === environment.session.traceLoadId
        && draftLoadId === environment.session.draftLoadId;
      const restored = actions.draftText();
      snapshotStrokes = state.strokes;
      // Copies stay as they were saved; editing one starts its own draft.
      id = row.kind === 'draft' ? row.id : uuid();
      revision = row.kind === 'draft' ? row.revision : 0;
      name = row.name || 'Untitled drawing'; savedText = text; desired = text; conflict = false;
      remember();
      // The browser copy follows the drawing now open, or a relaunch would
      // read the drawing it replaced as newer edits to this one.
      actions.cacheDraft();
      actions.open();
      const parsed = JSON.parse(text);
      if (parsed.reference && environment.ImageClass) {
        const image = new environment.ImageClass();
        await new Promise(resolve => {
          image.onload = () => {
            if (currentRestore()) state.trace = image;
            resolve();
          };
          image.onerror = () => { status('Drawing restored; its reference image could not be opened.'); resolve(); };
          image.src = parsed.reference;
        });
        if (currentRestore() && state.trace) {
          await environment.session.coastline?.setReference(parsed.reference, parsed.detection);
        }
      }
      if (!currentRestore()) return;
      if (recoverHistory && restored === actions.draftText()) {
        await actions.restoreKeptHistory(actions.draftText(), {exactField: typeof parsed.field_float32 === 'string'});
      }
      actions.rebuildSurface(); actions.requestDraw(); actions.syncControls();
      node('drawing-drafts-modal')?.classList.add('hidden');
      node('drawing-draft-name').value = name;
      status('Opened {name}. Edits are kept as a draft.', {name});
    }
    function recoverDrawing(hadLocal) {
      if (ready) return ready;
      const initial = actions.draftText(true);
      let recoveryLoadId = environment.session.traceLoadId;
      let recoveryDraftId = environment.session.draftLoadId || 0;
      const currentRecovery = () => recoveryLoadId === environment.session.traceLoadId
        && recoveryDraftId === (environment.session.draftLoadId || 0);
      async function restoreRow(row, message, values) {
        recoveryLoadId += 1;
        recoveryDraftId += 1;
        recovering = true;
        try { await restore(row, true); } finally { recovering = false; }
        status(message, values);
      }
      ready = (async () => {
        try {
          if (hadLocal) {
            // The browser copy is quantized and leaves out the reference
            // image, so a matching disk version is what reopens. When they
            // differ the newer one wins and the other is kept.
            let row = null;
            if (revision > 0) row = await readDraft(id);
            else {
              const recent = (await retried({action: 'list'})).drafts.find(item => item.kind === 'draft');
              if (recent) row = await readDraft(recent.id);
            }
            if (!currentRecovery()) return;
            if (initial !== actions.draftText(true)) { forkOpenDrawing(); return; }
            const comparable = text => {
              const value = JSON.parse(text); delete value.field_float32; delete value.drawing_before_trace;
              value.reference = null; value.detection = null;
              return JSON.stringify(value);
            };
            if (row && comparable(initial) === comparable(row.text)) {
              await restoreRow(row, 'Previous drawing restored; saving its draft on disk…');
            } else if (row && row.id === id && row.revision > revision) {
              // Saved since in another window: the disk is newer. Keep this
              // browser's version as its own copy, once.
              await api({action: 'save', id: uuid(), revision: 0, kind: 'backup',
                name: 'Recovered browser draft', text: initial});
              if (!currentRecovery() || initial !== actions.draftText(true)) { forkOpenDrawing(); return; }
              await restoreRow(row, 'Opened the newer version saved on disk. The version this browser held is kept as Recovered browser draft.');
            } else if (row && row.id === id) {
              // A disk save failed before the app closed: these edits are
              // newer. The reference image and the drawing before tracing
              // never change within one draft, so they come from disk.
              const value = JSON.parse(initial), disk = JSON.parse(row.text);
              delete value.field_float32;
              for (const key of ['reference', 'detection', 'drawing_before_trace']) {
                if (disk[key] != null) value[key] = disk[key];
              }
              await restoreRow({...row, text: JSON.stringify(value)}, 'Latest edits restored; saving them on disk…');
              savedText = null;
            } else {
              // Never saved, or its disk draft was deleted: the browser copy
              // is the only one. Another drawing's draft stays as it is.
              if (revision > 0 && !row) { revision = 0; remember(); }
              await actions.restoreKeptHistory(actions.draftText());
              status('Latest edits restored; saving them on disk…');
            }
            return;
          }
          const data = await retried({action: 'list'});
          if (!currentRecovery()) return;
          const recent = data.drafts.find(row => row.kind === 'draft');
          if (!recent) return;
          const row = initial === actions.draftText(true) ? await readDraft(recent.id) : null;
          if (!currentRecovery()) return;
          // Never replace drawing strokes made while the disk read was
          // pending, nor save them over the drawing that was not read.
          if (!row || initial !== actions.draftText(true)) { if (revision > 0) forkOpenDrawing(); return; }
          await restoreRow(row, 'Opened {name}. Edits are kept as a draft.', {name: row.name || t('Untitled drawing')});
        } catch (error) {
          if (!currentRecovery()) return;
          // The disk copy could not be read, so it is never overwritten:
          // this canvas saves as a draft of its own.
          if (revision > 0) forkOpenDrawing();
          const text = 'Could not read saved drawings: {message}. This canvas is saved as a separate draft; the copy on disk is kept in Drawings & drafts.';
          status(text, {message: error.message});
          actions.notice?.(t(text, {message: error.message}), 15000);
        }
      })();
      // Migrate a recoverable browser draft even if its cache has no identity.
      void ready.then(() => {
        if (!currentRecovery()) return;
        if (hadLocal || desired !== null) { desired = actions.draftText(true); return flush(); }
      });
      return ready;
    }
    async function saveDrawingCopy(label, supplied) {
      if (ready) await ready;
      const text = supplied || actions.draftText(true);
      if (!text) return false;
      const title = label || node('drawing-draft-name')?.value?.trim() || name;
      // Copies the app takes on its own (before clearing or tracing, beside
      // an export) are backups, of which only the newest few are kept.
      const kind = label || supplied ? 'backup' : 'saved';
      try {
        await api({action: 'save', id: uuid(), revision: 0, kind, name: title, text});
        if (conflict) { id = uuid(); revision = 0; savedText = null; conflict = false; }
        if (!label) name = title;
        desired = actions.draftText(true); remember();
        status('Editable copy saved in Drawings & drafts');
        return true;
      } catch (error) { status('Copy not saved in the app: {message}. Download a draft backup to keep your edits.', {message: error.message}); return false; }
    }
    function backup() {
      const text = actions.draftText(true);
      if (!text) { status('Open a drawing before saving a draft backup.'); return; }
      const href = win.URL.createObjectURL(new win.Blob([text], {type: 'application/json'}));
      const link = doc.createElement('a'); link.href = href;
      link.download = `${name.replace(/[^\w.-]+/g, '-')}.cartovox-drawing.json`;
      doc.body.appendChild(link); link.click(); link.remove();
      win.setTimeout(() => win.URL.revokeObjectURL(href), 60000);
    }
    async function loadFile(file) {
      if (!file || file.size > 96 * 1024 * 1024) { status('Choose a drawing draft smaller than 96 MB.'); return false; }
      try {
        const text = await file.text();
        await api({action: 'validate', text});
        if (!await flushDraft()) return false;
        await restore({text, id: uuid(), revision: 0, name: file.name.replace(/\.cartovox-drawing\.json$/, ''), kind: 'draft'});
        savedText = null; return flushDraft();
      } catch (error) { status('Could not open draft backup: {message}', {message: error.message}); return false; }
    }
    const KIND_LABELS = {draft: 'Draft', saved: 'Saved drawing', backup: 'Automatic copy'};
    async function deleteDrawing(row) {
      const kind = t(KIND_LABELS[row.kind] || 'Drawing');
      // The confirmation opens beneath this shelf, so the shelf steps aside.
      node('drawing-drafts-modal')?.classList.add('hidden');
      const confirmed = context.requestConfirmation ? await context.requestConfirmation({
        eyebrow: 'Drawings & drafts', title: t('Delete {name}?', {name: row.name}),
        description: t('{kind} saved {date}. It is removed from this computer and cannot be restored. Your other drawings and copies are kept.', {kind, date: new Date(row.saved_at).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.())}),
        confirmLabel: 'Delete drawing',
      }) : true;
      let note = null;
      if (confirmed) {
        try { await api({action: 'delete', id: row.id}); note = ['Deleted {name}.', {name: row.name}]; }
        catch (error) { note = error.missing ? ['{name} was already deleted.', {name: row.name}] : ['Could not delete {name}: {message}.', {name: row.name, message: error.message}]; }
      }
      await openDrawingLibrary(note);
    }
    async function openDrawingLibrary(note = null) {
      initDrawingLibrary();
      const modal = node('drawing-drafts-modal'), list = node('drawing-drafts-list');
      modal?.classList.remove('hidden'); list?.replaceChildren();
      node('drawing-draft-name').value = name;
      node('drawing-draft-save').disabled = !state.field;
      node('drawing-draft-backup').disabled = !state.field;
      status('Loading drawings & drafts…');
      // A failed autosave must not hide the recovery list or file controls.
      const settled = await flushDraft();
      try {
        const data = await api({action: 'list'});
        const parts = [note, settled ? null : ['Your open edits are not saved on disk.'],
          data.damaged ? ['{count} unreadable drawing file(s) were preserved.', {count: data.damaged}] : null,
          data.drafts.length ? ['Choose a drawing to continue. Saved copies keep the complete editable drawing.']
            : ['No saved drawings yet. Draw on the canvas to start an automatic draft.']].filter(Boolean);
        statusText(parts.map(([key, values]) => fill(key, values)).join(' '),
          parts.map(([key, values]) => t(key, values)).join(' '));
        for (const row of data.drafts) {
          const item = doc.createElement('div');
          item.className = 'drawing-draft-item';
          const button = doc.createElement('button');
          button.type = 'button'; button.className = 'btn btn-ghost tracing-draft-row';
          button.textContent = `${row.name} · ${t(KIND_LABELS[row.kind] || 'Drawing')} · ${new Date(row.saved_at).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.())} · ${row.width} × ${row.height} · ${row.source_name || t('Blank canvas')}`;
          if (row.thumbnail) {
            const picture = doc.createElement('img');
            picture.src = row.thumbnail;
            picture.alt = '';
            button.prepend(picture);
          }
          button.addEventListener('click', async () => {
            button.disabled = true;
            try {
              if (!await flushDraft()) return;
              await restore((await api({action: 'read', id: row.id})).draft);
            } catch (error) { status('Could not open drawing: {message}. Your current drawing was kept.', {message: error.message}); }
            finally { button.disabled = false; }
          });
          item.appendChild(button);
          // The drawing open now keeps its draft; it is saving into it.
          if (row.kind !== 'draft' || row.id !== id) {
            const remove = doc.createElement('button');
            remove.type = 'button'; remove.className = 'btn btn-ghost btn-sm drawing-draft-delete';
            remove.textContent = t('Delete');
            remove.setAttribute('aria-label', t('Delete {name} ({kind})', {name: row.name, kind: t(KIND_LABELS[row.kind] || 'Drawing')}));
            remove.addEventListener('click', () => { void deleteDrawing(row); });
            item.appendChild(remove);
          }
          list.appendChild(item);
        }
      } catch (error) { status('Could not list drawings: {message}. You can download or open a draft backup below.', {message: error.message}); }
      node('drawing-drafts-close')?.focus();
    }
    async function resetDrawingDraft(beforeClear) {
      if (!await flushDraft()) return false;
      if (typeof beforeClear === 'function') beforeClear();
      id = uuid(); revision = 0; name = 'Untitled drawing'; desired = savedText = null; snapshotStrokes = 0; remember();
      node('drawing-draft-name').value = name;
      return actions.clearDraft();
    }
    function initDrawingLibrary() {
      if (initialized) return;
      initialized = true;
      node('drawing-drafts-close')?.addEventListener('click', () => node('drawing-drafts-modal').classList.add('hidden'));
      node('drawing-open-tracing')?.addEventListener('click', () => {
        node('drawing-drafts-modal').classList.add('hidden'); actions.close();
      });
      node('drawing-open-image')?.addEventListener('click', async () => {
        if (!await flushDraft()) return;
        node('drawing-drafts-modal').classList.add('hidden');
        actions.open();
        if (ready) await ready;
        node('world-canvas-file').click();
      });
      node('drawing-draft-save')?.addEventListener('click', async () => { if (await saveDrawingCopy()) await openDrawingLibrary(); });
      node('drawing-draft-backup')?.addEventListener('click', backup);
      node('drawing-draft-open')?.addEventListener('click', () => node('drawing-draft-file')?.click());
      node('drawing-draft-file')?.addEventListener('change', event => { void loadFile(event.target.files?.[0]); event.target.value = ''; });
      node('drawing-draft-new')?.addEventListener('click', async () => {
        if (!await resetDrawingDraft()) return;
        state.draftLoaded = true; actions.open();
        node('drawing-drafts-modal').classList.add('hidden');
        status('New drawing. Your previous drawings are kept in Drawings & drafts.');
      });
      node('drawing-draft-name')?.addEventListener('change', event => { name = event.target.value.trim() || 'Untitled drawing'; savedText = null; void flushDraft(); });
      win.addEventListener?.('beforeunload', event => {
        if (state.field) actions.saveDraft();
        if (dirty() || actions.hasPendingLabelEdits() || actions.exportPending() || actions.tracePending()) {
          void flush(); event.preventDefault(); event.returnValue = '';
        }
      });
      doc.addEventListener?.('visibilitychange', () => { if (doc.hidden) void flushDraft(); });
    }
    initDrawingLibrary();
    // Do not serialize a large saved drawing a second time just to close it.
    function needsWrite() {
      return Boolean(state.draftTimer || task || dirty() || state.strokes !== snapshotStrokes
        || actions.exportPending() || actions.tracePending());
    }
    return {needsWrite, durableChanged, flushDraft, recoverDrawing, saveDrawingCopy, openDrawingLibrary, resetDrawingDraft, dirty};
  }
  return {create};
});
