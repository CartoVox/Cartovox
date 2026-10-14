/* Disk-backed drawings, editable snapshots, and visible recovery controls. */
(function(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasDrafts = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  const IDENTITY_KEY = 'cartovox.worldCanvasDraft.identity';
  function create(environment) {
    const {actions, context, doc, node, state, storage, win} = environment;
    if (!context.durableDrafts) return {flushDraft: async () => true};
    const uuid = () => win.crypto.randomUUID().replaceAll('-', '');
    let id = uuid(), revision = 0, name = 'Untitled drawing';
    let desired = null, savedText = null, task = null, ready = null, recovering = false;
    let initialized = false, conflict = false;
    try {
      const held = JSON.parse(storage?.getItem?.(IDENTITY_KEY) || 'null');
      if (/^[a-f0-9]{32}$/.test(held?.id) && Number.isInteger(held?.revision)) {
        id = held.id; revision = held.revision; name = held.name || name;
      }
    } catch (_) { /* Legacy drafts are migrated on their first save. */ }
    function status(message) {
      const el = node('world-canvas-save-status');
      if (el) {
        el.title = message;
        el.textContent = /not saved|could not|still saving/i.test(message)
          ? 'Draft not saved. Open Drawings & drafts.'
          : message.startsWith('Saving') ? 'Saving draft…'
          : message.startsWith('Editable copy saved') ? 'Editable copy saved'
          : message.startsWith('Draft saved') ? 'Draft saved'
          : message.startsWith('Opened') ? 'Drawing restored' : '';
      }
      const note = node('drawing-drafts-status');
      if (note) note.textContent = message;
    }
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
          const error = new Error(data.error || 'Could not save the drawing');
          error.conflict = response.status === 409;
          throw error;
        }
        return data;
      } finally { if (timeout) environment.cancel(timeout); }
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
          const data = await api({action: 'save', id: saveId, revision, name, kind: 'draft', text});
          revision = data.revision; savedText = text; conflict = false; remember();
          status('Draft saved in Drawings & drafts');
          return true;
        } catch (error) {
          conflict = Boolean(error.conflict);
          status(`Draft not saved on disk: ${error.message}. Keep this canvas open; save a copy or download a draft backup.`);
          context.notifySaveFailure?.(error.message + ' Keep the canvas open, or download an editable draft backup from Drawings & drafts.');
          return false;
        } finally { task = null; }
      })();
      return task;
    }
    function durableChanged(text) {
      if (!text) return;
      desired = text;
      // Autosaves serialize at the canvas's existing debounce; flush errors
      // are visible and never become an unhandled promise rejection.
      if (!recovering) void flush();
    }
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
      if (!actions.restoreDraft(text)) throw Error('The saved drawing is unreadable. Your open drawing was kept.');
      const loadId = ++environment.session.traceLoadId;
      const draftLoadId = environment.session.draftLoadId;
      const currentRestore = () => loadId === environment.session.traceLoadId
        && draftLoadId === environment.session.draftLoadId;
      const restored = actions.draftText();
      id = row.kind === 'saved' ? uuid() : row.id;
      revision = row.kind === 'saved' ? 0 : row.revision;
      name = row.name || 'Untitled drawing'; savedText = text; desired = text; conflict = false;
      remember();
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
      status(`Opened ${name}. Edits are kept as a draft.`);
    }
    function recoverDrawing(hadLocal) {
      if (ready) return ready;
      const initial = actions.draftText(true);
      let recoveryLoadId = environment.session.traceLoadId;
      let recoveryDraftId = environment.session.draftLoadId || 0;
      const currentRecovery = () => recoveryLoadId === environment.session.traceLoadId
        && recoveryDraftId === (environment.session.draftLoadId || 0);
      ready = (async () => {
        try {
          if (hadLocal) {
            // The browser cache is quantized and can omit the reference image.
            // Prefer the matching disk version rather than overwriting its
            // exact heights with the lower precision recovery cache.
            let row = null;
            if (revision > 0) row = (await api({action: 'read', id})).draft;
            else {
              const recent = (await api({action: 'list'})).drafts.find(item => item.kind === 'draft');
              if (recent) row = (await api({action: 'read', id: recent.id})).draft;
            }
            if (!currentRecovery()) return;
            if (row) {
              if (initial !== actions.draftText(true)) { forkOpenDrawing(); return; }
              const comparable = text => {
                const value = JSON.parse(text); delete value.field_float32; value.reference = null; value.detection = null;
                return JSON.stringify(value);
              };
              if (comparable(initial) !== comparable(row.text)) {
                // A quota failure can leave an older browser cache next to a
                // newer disk draft. Preserve both; never autosave the stale
                // cache over the newer drawing.
                conflict = true;
                await api({action: 'save', id: uuid(), revision: 0, kind: 'saved',
                  name: 'Recovered browser draft', text: initial});
              }
              if (!currentRecovery()) return;
              if (initial !== actions.draftText(true)) { forkOpenDrawing(); return; }
              recoveryLoadId += 1;
              recoveryDraftId += 1;
              recovering = true;
              try { await restore(row, true); } finally { recovering = false; }
            }
            else if (initial === actions.draftText(true)) await actions.restoreKeptHistory(actions.draftText());
            status('Previous drawing restored; saving its draft on disk…'); return;
          }
          const data = await api({action: 'list'});
          if (!currentRecovery()) return;
          const recent = data.drafts.find(row => row.kind === 'draft');
          // Never replace drawing strokes made while the disk read was pending.
          if (recent && initial === actions.draftText(true)) {
            const row = (await api({action: 'read', id: recent.id})).draft;
            if (!currentRecovery() || initial !== actions.draftText(true)) return;
            recoveryLoadId += 1;
            recoveryDraftId += 1;
            recovering = true;
            try { await restore(row, true); } finally { recovering = false; }
          }
        } catch (error) {
          if (!currentRecovery()) return;
          if (hadLocal && revision > 0) conflict = true;
          status(`Could not check saved drawings: ${error.message}. Open Drawings & drafts to retry.`);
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
      try {
        await api({action: 'save', id: uuid(), revision: 0, kind: 'saved', name: title, text});
        if (conflict) { id = uuid(); revision = 0; savedText = null; conflict = false; }
        if (!label) name = title;
        desired = actions.draftText(true); remember();
        status('Editable copy saved in Drawings & drafts');
        return true;
      } catch (error) { status(`Copy not saved in the app: ${error.message}. Download a draft backup to keep your edits.`); return false; }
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
      } catch (error) { status(`Could not open draft backup: ${error.message}`); return false; }
    }
    async function openDrawingLibrary() {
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
        status(`${settled ? '' : 'Your open edits are not saved on disk. '}${data.damaged
          ? `${data.damaged} unreadable drawing file(s) were preserved. ` : ''}${data.drafts.length
          ? 'Choose a drawing to continue. Saved copies keep the complete editable drawing.'
          : 'No saved drawings yet. Draw on the canvas to start an automatic draft.'}`);
        for (const row of data.drafts) {
          const button = doc.createElement('button');
          button.type = 'button'; button.className = 'btn btn-ghost tracing-draft-row';
          button.textContent = `${row.name} · ${row.kind === 'saved' ? 'Saved drawing' : 'Draft'} · ${new Date(row.saved_at).toLocaleString()} · ${row.width} × ${row.height}`;
          button.addEventListener('click', async () => {
            button.disabled = true;
            try {
              if (!await flushDraft()) return;
              await restore((await api({action: 'read', id: row.id})).draft);
            } catch (error) { status(`Could not open drawing: ${error.message}. Your current drawing was kept.`); }
            finally { button.disabled = false; }
          });
          list.appendChild(button);
        }
      } catch (error) { status(`Could not list drawings: ${error.message}. You can download or open a draft backup below.`); }
      node('drawing-drafts-close')?.focus();
    }
    async function resetDrawingDraft(beforeClear) {
      if (!await flushDraft()) return false;
      if (typeof beforeClear === 'function') beforeClear();
      id = uuid(); revision = 0; name = 'Untitled drawing'; desired = savedText = null; remember();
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
    return {durableChanged, flushDraft, recoverDrawing, saveDrawingCopy, openDrawingLibrary, resetDrawingDraft, dirty};
  }
  return {create};
});
