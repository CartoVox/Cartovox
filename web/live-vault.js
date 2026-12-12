/* A live vault: a folder on disk (an Obsidian vault, say) kept in two-way
   sync with the world's Compendium (world/live_vault.py).

   While a world with a linked folder is open the panel asks every few seconds
   whether either side changed (a read that takes no lock), and syncs only
   when something did. Pages deleted in the folder wait here for a yes or no,
   a page changed on both sides is shown side by side with three choices, and
   an edit to a page CartoVox writes is refused with a way to put CartoVox's
   page back. Nothing is lost: what a choice replaces is kept in the world. */
(function attachAtlasLiveVault(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLiveVault = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function liveVaultModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const POLL_MS = 4000;

  function create(context) {
    const doc = context.document, state = context.state, win = context.window;
    const el = id => doc.getElementById(id);
    let timer = null, owner = null, sequence = 0, mounted = false, busy = false, comparing = null;
    const bridge = () => win.pywebview?.api;

    function message(text) { const node = el('live-vault-status'); if (node) node.textContent = text; }

    async function call(action, extra = {}) {
      const world = state.activeWorldId;
      const response = await context.fetch(`/api/worlds/${encodeURIComponent(world)}/codex/vault-sync`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({action, ...extra}),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw Error(data.error || t('The live vault could not be reached.'));
      return data;
    }

    function when(stamp) {
      if (!stamp) return t('never');
      const seconds = Date.parse(stamp) / 1000;
      if (Number.isNaN(seconds)) return String(stamp);
      // In the interface language, not the device's (web/formatting.js).
      return globalThis.AtlasFormatting?.dateText?.(seconds, {dateStyle: 'medium', timeStyle: 'short'})
        || String(stamp);
    }

    function button(label, onClick, title = '') {
      const node = doc.createElement('button');
      node.type = 'button'; node.className = 'btn btn-ghost btn-sm'; node.textContent = label;
      if (title) node.title = title;
      node.addEventListener('click', onClick);
      return node;
    }

    function issue(kind, row, actions) {
      const item = doc.createElement('li');
      item.dataset.kind = kind;
      const path = doc.createElement('span');
      path.className = 'live-vault-page'; path.textContent = row.page;
      const note = doc.createElement('span');
      note.className = 'side-note';
      note.textContent = kind === 'conflict' ? t('Changed in CartoVox and in the folder')
        : kind === 'delete' ? t('Deleted in the folder')
          : row.owner === 'name' ? t('This name cannot be saved on every system; rename it in the folder.')
            : t('CartoVox writes this page; an edit made in the folder is not taken in.');
      const row_actions = doc.createElement('span');
      row_actions.className = 'live-vault-actions';
      actions.forEach(node => row_actions.append(node));
      item.append(path, note, row_actions);
      return item;
    }

    function render(data) {
      const linked = Boolean(data?.linked);
      el('live-vault-unlinked').hidden = linked;
      el('live-vault-linked').hidden = !linked;
      el('live-vault-facts').hidden = !linked;
      el('live-vault-choose').hidden = !bridge()?.choose_live_vault;
      const list = el('live-vault-issues');
      list.replaceChildren();
      if (!linked) {
        message(state.activeWorldId ? t('Link a folder to keep it in step with this Compendium.')
          : t('Open a saved world to link a folder.'));
        return;
      }
      el('live-vault-folder').textContent = data.folder;
      el('live-vault-last').textContent = when(data.last_sync);
      for (const row of data.conflicts || []) {
        list.append(issue('conflict', row, [button(t('Compare'), () => compare(row.page))]));
      }
      for (const row of data.deletes || []) {
        list.append(issue('delete', row, [
          button(t('Delete in CartoVox'), () => act('live-delete', {page: row.page, delete: true}),
            t('Move this page to the Compendium’s trash.')),
          button(t('Keep it'), () => act('live-delete', {page: row.page, delete: false}),
            t('Write the page back into the folder.')),
        ]));
      }
      for (const row of data.refused || []) {
        list.append(issue('refused', row, row.owner === 'name' ? [] : [
          button(t('Put CartoVox’s page back'), () => act('live-restore', {page: row.page}),
            t('Your edited copy is kept in the world folder.')),
        ]));
      }
      const waiting = (data.conflicts || []).length + (data.deletes || []).length + (data.refused || []).length;
      if (!data.reachable) message(t('The linked folder cannot be reached. Nothing is synced until it is back.'));
      else if (waiting === 1) message(t('1 page waits for you.'));
      else if (waiting) message(t('{count} pages wait for you.', {count: waiting}));
      else message(t('In step. Watching for changes every few seconds.'));
    }

    async function refresh() {
      const world = state.activeWorldId, ticket = ++sequence;
      if (!world) { render(null); stop(); return; }
      try {
        const data = await call('live-status');
        if (world !== state.activeWorldId || ticket !== sequence) return;
        render(data);
        if (data.linked) watch(); else stop();
      } catch (error) {
        if (world === state.activeWorldId && ticket === sequence) message(error.message);
      }
    }

    async function act(action, extra = {}) {
      const world = state.activeWorldId;
      if (!world || busy) return;
      busy = true;
      try {
        const data = await call(action, extra);
        if (world !== state.activeWorldId) return;
        render(data);
        if (data.changed || ['live-delete', 'live-resolve', 'live-link'].includes(action)) await context.changed();
        if (data.linked) watch(); else stop();
      } catch (error) {
        if (world === state.activeWorldId) message(error.message);
      } finally { busy = false; }
    }

    async function poll() {
      if (busy || state.activeWorldId !== owner) { if (state.activeWorldId !== owner) clear(); return; }
      if (doc.visibilityState === 'hidden') return;
      try {
        const data = await call('live-pending');
        if (state.activeWorldId !== owner) return;
        if (!data.linked) { stop(); render(data); return; }
        if (data.changes) await act('live-sync');
      } catch (_error) { /* the next poll tries again */ }
    }

    function stop() { if (timer !== null) win.clearInterval(timer); timer = null; owner = null; }
    function watch() {
      if (timer !== null && owner === state.activeWorldId) return;
      stop(); owner = state.activeWorldId;
      timer = win.setInterval(poll, POLL_MS);
    }

    async function compare(page) {
      const world = state.activeWorldId;
      try {
        const data = await call('live-compare', {page});
        if (world !== state.activeWorldId) return;
        comparing = page;
        el('live-vault-compare-page').textContent = page;
        el('live-vault-compendium').textContent = data.compendium;
        el('live-vault-vault').textContent = data.vault;
        const dialog = el('live-vault-compare');
        if (!dialog.open) dialog.showModal();
      } catch (error) { message(error.message); }
    }

    async function choose(choice) {
      const page = comparing;
      el('live-vault-compare').close();
      comparing = null;
      if (page) await act('live-resolve', {page, choice});
    }

    async function link(folder) {
      const typed = String(folder || '').trim();
      if (!typed) { message(t('Type the full path of a folder.')); return; }
      message(t('Linking…'));
      await act('live-link', {folder: typed});
    }

    async function chooseFolder() {
      try {
        const result = await bridge()?.choose_live_vault?.();
        if (!result || result.cancelled) return;
        if (!result.ok) throw Error(result.error || t('The folder could not be chosen.'));
        await link(result.folder);
      } catch (error) { message(error.message); }
    }

    function clear() { sequence++; stop(); comparing = null; refresh(); }

    function mount() {
      if (mounted) return;
      mounted = true;
      el('live-vault-link')?.addEventListener('click', () => link(el('live-vault-path').value));
      el('live-vault-path')?.addEventListener('keydown', event => {
        if (event.key === 'Enter') { event.preventDefault(); link(event.target.value); }
      });
      el('live-vault-choose')?.addEventListener('click', chooseFolder);
      el('live-vault-sync')?.addEventListener('click', () => act('live-sync'));
      el('live-vault-unlink')?.addEventListener('click', () => act('live-unlink'));
      el('live-vault-compare')?.querySelectorAll('[data-live-choice]').forEach(node => {
        node.addEventListener('click', () => choose(node.dataset.liveChoice));
      });
      el('live-vault-compare-later')?.addEventListener('click', () => { comparing = null; el('live-vault-compare').close(); });
      win.addEventListener('pagehide', stop);
      refresh();
    }

    return {mount, refresh, clear};
  }
  return {create};
}));
