/* A live vault: a folder on disk (an Obsidian vault, say) kept in two-way
   sync with the world's Compendium (world/live_vault.py).

   While a world with a linked folder is open the panel asks every few seconds
   whether either side changed (a read that takes no lock), and syncs only
   when something did. What the folder changed is brought back by the vault
   engine (world/vault_sync.py): an edit to a CartoVox page becomes lore
   edits, chapters and imported pages save through their own history. Pages
   deleted in the folder wait here for a yes or no, a page changed on both
   sides is shown side by side with the choices its owner allows, and a file
   CartoVox could not read waits with a way to put CartoVox's copy back.
   Nothing is lost: what a choice replaces is kept in the world. */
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
          : t('CartoVox could not bring this file back; the folder’s copy is left as it is.');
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
        const options = row.options || [];
        const remove = options.includes('trash')
          ? button(t('Delete in CartoVox'), () => act('live-delete', {page: row.page, delete: true}),
            t('Move this page to the Compendium’s trash.'))
          : options.includes('hide')
            ? button(t('Leave it out'), () => act('live-delete', {page: row.page, delete: true}),
              t('CartoVox stops writing this page to the folder; the Compendium panel can show it again.'))
            : null;
        list.append(issue('delete', row, [remove,
          button(t('Keep it'), () => act('live-delete', {page: row.page, delete: false}),
            t('Write the page back into the folder.')),
        ].filter(Boolean)));
      }
      for (const row of data.unread || []) {
        list.append(issue('unread', row, [
          button(t('Put CartoVox’s page back'), () => act('live-restore', {page: row.page}),
            t('The folder’s copy is kept in the world folder.')),
        ]));
      }
      const waiting = (data.conflicts || []).length + (data.deletes || []).length + (data.unread || []).length;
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
        for (const side of ['compendium', 'vault']) {
          const {author, modified} = data.versions?.[side] || {};
          el('live-vault-' + side).textContent = data[side];
          el('live-vault-' + side + '-info').textContent = [
            author || t('Author not recorded'), modified && when(modified),
          ].filter(Boolean).join(' · ');
        }
        // Only the choices this page's owner allows (an image has no "both").
        el('live-vault-compare').querySelectorAll('[data-live-choice]').forEach(node => {
          node.hidden = !(data.choices || []).includes(node.dataset.liveChoice);
        });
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

    /* "Your pages": the author's pages no other view shows (world/your_pages.py),
       read here with their [[links]] opening dossiers, or each other. */
    let pagesTicket = 0, openPage = null;

    function node(tag, text, className) {
      const made = doc.createElement(tag);
      if (text !== undefined && text !== null) made.textContent = text;
      if (className) made.className = className;
      return made;
    }

    function splitProperties(markdown) {
      const text = String(markdown || '');
      const match = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/.exec(text);
      if (!match) return {properties: [], body: text};
      const properties = match[1].split(/\r?\n/).map(line => line.match(/^([^:#\s][^:]*):\s*(.*)$/))
        .filter(Boolean).map(found => [found[1].trim(), found[2].trim()]);
      return {properties, body: text.slice(match[0].length)};
    }

    async function renderPages(path = openPage) {
      const host = context.host?.();
      const world = state.activeWorldId, ticket = ++pagesTicket;
      if (!host) return;
      if (!world) { host.replaceChildren(node('h1', t('Your pages')), node('p', t('Open a saved world to read its pages.'), 'side-note')); return; }
      try {
        const listing = await call('pages-list');
        if (ticket !== pagesTicket || world !== state.activeWorldId || state.activeCodexView !== 'your_pages') return;
        if (path && listing.pages.some(row => row.path === path)) { await showPage(path, listing, ticket); return; }
        openPage = null;
        const parts = [node('h1', t('Your pages')),
          node('p', t('Pages you keep in the Compendium that no other view shows: pages written in your vault, notes inbox captures, writing imports. Read them here; edit them where they live.'), 'side-note')];
        if (!listing.pages.length) {
          parts.push(node('p', t('No pages of your own yet. Write one in a linked live vault, or bring a vault back.')));
        } else {
          const list = node('ul', null, 'your-pages-list');
          for (const row of listing.pages) {
            const item = node('li');
            const open = node('button', row.title, 'btn btn-ghost btn-sm your-pages-open');
            open.type = 'button';
            open.dataset.page = row.path;
            open.addEventListener('click', () => { openPage = row.path; renderPages(row.path); });
            item.append(open);
            if (row.folder) item.append(node('span', row.folder, 'side-note'));
            list.append(item);
          }
          parts.push(list);
          if (listing.truncated) parts.push(node('p', t('Only the first 2,000 pages are listed.'), 'side-note'));
        }
        host.replaceChildren(...parts);
      } catch (error) {
        if (ticket === pagesTicket) host.replaceChildren(node('h1', t('Your pages')), node('p', error.message, 'side-note'));
      }
    }

    async function showPage(path, listing, ticket) {
      const host = context.host?.();
      const world = state.activeWorldId;
      const data = await call('pages-read', {page: path});
      if (ticket !== pagesTicket || world !== state.activeWorldId || !host) return;
      const titles = new Map(listing.pages.map(row => [row.title.toLocaleLowerCase(), row.path]));
      const bar = node('div', null, 'writing-transfer-row your-page-bar');
      const back = node('button', t('All your pages'), 'btn btn-ghost btn-sm');
      back.type = 'button';
      back.addEventListener('click', () => { openPage = null; renderPages(null); });
      bar.append(back);
      if (listing.live && bridge()?.open_vault_page) {
        const external = node('button', t('Open in your vault'), 'btn btn-ghost btn-sm');
        external.type = 'button';
        external.title = t('Open this page from the linked folder in your Markdown app.');
        external.addEventListener('click', async () => {
          const result = await bridge().open_vault_page(world, path);
          if (result && !result.ok && result.error) note.textContent = result.error;
        });
        bar.append(external);
      }
      const note = node('p', null, 'side-note');
      note.setAttribute('role', 'status');
      const {properties, body} = splitProperties(data.markdown);
      // A page that opens with its own heading is titled by it, not twice.
      const titled = /^\s*#\s+\S/.test(body);
      const parts = [bar, ...(titled ? [] : [node('h1', data.title)]), node('p', data.path, 'vault-sync-path')];
      if (properties.length) {
        const list = node('dl', null, 'your-page-properties');
        for (const [key, value] of properties) list.append(node('dt', key), node('dd', value));
        parts.push(list);
      }
      const article = node('div', null, 'your-page-body');
      context.renderMarkdown?.(article, body);
      // A link to another of these pages opens it here; any other link
      // goes on to the Compendium, which opens the dossier it names.
      article.addEventListener('click', event => {
        const link = event.target?.closest?.('[data-wikilink]');
        const target = link && titles.get(String(link.getAttribute('data-wikilink')).split('#')[0].toLocaleLowerCase());
        if (!target) return;
        event.preventDefault();
        event.stopPropagation();
        openPage = target;
        renderPages(target);
      });
      parts.push(article, note);
      host.replaceChildren(...parts);
    }

    function clear() { sequence++; stop(); comparing = null; openPage = null; refresh(); }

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

    return {mount, refresh, clear, renderPages};
  }
  return {create};
}));
