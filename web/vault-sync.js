/* An edited Obsidian vault, brought back (world/vault_sync.py).

   The author exported the Compendium as a vault, wrote in it in Obsidian, and
   picks the folder (or a zip of it) here. Nothing is written until they have
   read the review: each page they changed, what it will become -- their own
   page replaced, a CartoVox page's words turned into lore edits and kept
   lines, a new page kept as theirs -- and every page changed on both sides
   since the export, which stays as CartoVox has it unless they choose. One
   sync can be undone, and the lines kept on CartoVox's pages are listed so
   each page's can be let go. A page moved to another folder in Obsidian is
   moved here too; a deleted one stays unless the author chooses, in the
   review, to trash their own page or leave a generated one out of the vault
   (listed here too, to be shown again). */
(function attachAtlasVaultSync(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVaultSync = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function vaultSyncModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const root = typeof globalThis !== 'undefined' ? globalThis : {};
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const MANIFEST = '.cartovox/vault-export.json';
  const IMAGE = /\.(?:png|jpe?g|gif|webp)$/i;
  /* What the server accepts in one request (studio_routes/request.py, a
     128 MB file as base64), less room for the rest of the body. */
  const MAX_UPLOAD_BYTES = 120 * 1024 * 1024;

  const STATUS_LABELS = Object.freeze({
    edited: 'Changed in your vault', renamed: 'Renamed in your vault', moved: 'Moved in your vault',
    new: 'New page', conflict: 'Changed on both sides', missing: 'Deleted in your vault',
  });
  const CHOICE_LABELS = Object.freeze({
    apply: 'Bring it back', skip: 'Leave it out', keep: 'Keep CartoVox’s',
    mine: 'Use mine', copy: 'Keep both (yours as a copy)', move: 'Move CartoVox’s page too',
    trash: 'Move it to the trash', hide: 'Leave it out of the vault',
  });

  /* The files of a picked folder the sync reads: its pages, its export
     record, and images the author added outside CartoVox's own folders.
     Obsidian's settings, the trash and CartoVox's drawn maps stay behind. */
  function vaultFiles(files) {
    return Array.from(files || []).filter(file => {
      const path = String(file.webkitRelativePath || file.name || '').replace(/\\/g, '/');
      if (path.endsWith(MANIFEST)) return true;
      const parts = path.split('/');
      if (parts.some(part => part.startsWith('.'))) return false;
      if (/\.md$/i.test(path)) return true;
      return IMAGE.test(path) && !parts.includes('_generated') && !parts.includes('Imported lore');
    });
  }

  /* The author's choice for each page, where they have one to make. */
  function decisions(review, chosen) {
    const out = {};
    for (const item of review?.items || []) {
      const choice = chosen?.[item.id];
      if (choice && choice !== item.default && (item.options || []).includes(choice)) out[item.id] = choice;
    }
    return out;
  }

  /* How many pages the chosen actions will write, for the button. */
  function writes(review, chosen) {
    return (review?.items || []).filter(item => {
      const wanted = chosen?.[item.id];
      const choice = (item.options || []).includes(wanted) ? wanted : item.default;
      return !['keep', 'skip'].includes(choice);
    }).length;
  }

  function summary(review) {
    const counts = review?.counts || {};
    const parts = [];
    const edited = (counts.edited || 0) + (counts.renamed || 0);
    if (edited) parts.push(t('{count} changed', { count: edited }));
    if (counts.moved) parts.push(t('{count} moved', { count: counts.moved }));
    if (counts.new) parts.push(t('{count} new', { count: counts.new }));
    if (counts.conflict) parts.push(t('{count} changed on both sides', { count: counts.conflict }));
    // Deleted pages are only worth a word when something can be done about them.
    const deleted = (review?.items || []).filter(item => item.status === 'missing' && (item.options || []).length > 1).length;
    if (deleted) parts.push(t('{count} deleted', { count: deleted }));
    if (!parts.length) return t('Nothing in this vault differs from the world.');
    return t('{changes}. Nothing is written until you bring it back.', { changes: parts.join(', ') });
  }

  function create(context) {
    const { document: doc, state, escapeHtml, changed } = context;
    const request = context.fetch;
    const track = (task, options) => Helpers.trackWork(task, options, doc);
    const el = id => doc.getElementById(id);
    let upload = null, review = null, chosen = {}, owner = null, mounted = false, reading = 0;

    async function api(body, world = state.activeWorldId) {
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/codex/vault-sync`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) {
        const error = new Error(data.error || t('The vault could not be read.'));
        error.status = response.status;
        throw error;
      }
      return data;
    }

    function setStatus(message, isError = false) {
      const status = el('vault-sync-status');
      if (!status) return;
      status.textContent = message;
      status.classList.toggle('is-error', isError);
    }

    function readData(file) {
      return new Promise((resolve, reject) => {
        const reader = new root.FileReader();
        reader.onload = () => resolve(String(reader.result || '').split(',', 2)[1] || '');
        reader.onerror = () => reject(new Error(t('{name} could not be read.', { name: file.name })));
        reader.readAsDataURL(file);
      });
    }

    async function fromZip(file) {
      if (file.size > MAX_UPLOAD_BYTES) {
        throw new Error(t('That zip is larger than 120 MB. Choose the vault folder instead; only its pages are sent.'));
      }
      return { archive: await readData(file), label: file.name };
    }

    async function fromFolder(files) {
      const picked = vaultFiles(files);
      if (!picked.some(file => /\.md$/i.test(file.name))) {
        throw new Error(t('That folder holds no Markdown pages. Choose the vault folder you exported.'));
      }
      const size = picked.reduce((total, file) => total + file.size, 0);
      if (size > MAX_UPLOAD_BYTES * 0.74) throw new Error(t('The vault’s pages and images come to more than 88 MB.'));
      const rows = await Promise.all(picked.map(async file => ({
        path: String(file.webkitRelativePath || file.name), data: await readData(file),
      })));
      const top = String(picked[0].webkitRelativePath || '').split('/')[0] || 'the folder';
      return { files: rows, label: top };
    }

    function itemMarkup(item) {
      const options = item.options || [];
      const choice = chosen[item.id] || item.default;
      const select = options.length > 1
        ? `<label class="vault-sync-choice"><span data-i18n="What to do">What to do</span><select data-vault-choice="${escapeHtml(item.id)}">${
          options.map(option => `<option value="${option}"${option === choice ? ' selected' : ''}>${
            escapeHtml(t(CHOICE_LABELS[option] || option))}</option>`).join('')}</select></label>`
        : '';
      const changes = (item.changes || []).length
        ? `<ul class="vault-sync-changes">${item.changes.map(change => `<li><strong>${escapeHtml(change.label)}</strong>${
          change.value ? ` — ${escapeHtml(change.value)}` : ''}</li>`).join('')}</ul>` : '';
      const links = (item.links || []).length
        ? `<p class="vault-sync-links">${escapeHtml(t('Links:'))} ${item.links.map(link => `<span class="vault-sync-link is-${
          escapeHtml(link.status)}" title="${escapeHtml(link.status === 'found' ? link.paths[0] || ''
          : link.status === 'ambiguous' ? t('More than one page has this name') : t('No page has this name yet'))}">${
          escapeHtml(link.target)}</span>`).join(' ')}</p>` : '';
      const diff = (item.diff || []).length
        ? `<details class="vault-sync-diff"><summary data-i18n="Show the change">Show the change</summary><pre>${
          item.diff.map(line => `<span class="${line.startsWith('+') ? 'is-added' : line.startsWith('-')
            ? 'is-removed' : ''}">${escapeHtml(line)}</span>`).join('\n')}</pre></details>` : '';
      return `<article class="vault-sync-item" data-vault-item="${escapeHtml(item.id)}" data-status="${
        escapeHtml(item.status)}">
        <header><strong>${escapeHtml(item.title)}</strong>
          <span class="vault-sync-owner">${escapeHtml(item.owner_label || '')}</span>
          <span class="vault-sync-badge">${escapeHtml(t(STATUS_LABELS[item.status] || item.status))}</span></header>
        <p class="vault-sync-path">${escapeHtml(item.path)}</p>
        <p class="vault-sync-summary">${escapeHtml(item.summary || '')}</p>
        ${changes}${links}${select}${diff}
      </article>`;
    }

    function renderReview() {
      const host = el('vault-sync-items');
      if (!host || !review) return;
      // A deleted page the author can act on is listed with its choice; the
      // rest (chapters, imported pages) are named in one fold.
      const listed = review.items.filter(item => item.status !== 'missing' || (item.options || []).length > 1);
      const missing = review.items.filter(item => item.status === 'missing' && (item.options || []).length <= 1);
      const notes = (review.notes || []).map(note => `<p class="side-note">${escapeHtml(note)}</p>`).join('');
      const ignored = (review.ignored || []).length
        ? `<details class="vault-sync-missing"><summary>${escapeHtml(review.ignored.length === 1 ? t('1 file left out')
          : t('{count} files left out', { count: review.ignored.length }))}</summary><ul>${review.ignored.map(row =>
          `<li>${escapeHtml(row.path)} — ${escapeHtml(row.reason)}</li>`).join('')}</ul></details>` : '';
      host.innerHTML = `${notes}${listed.map(itemMarkup).join('')}${missing.length
        ? `<details class="vault-sync-missing"><summary>${escapeHtml(missing.length === 1
          ? t('1 page is not in your vault. CartoVox keeps it.')
          : t('{count} pages are not in your vault. CartoVox keeps them.', { count: missing.length }))}</summary><ul>${
          missing.slice(0, 200).map(item => `<li>${escapeHtml(item.path)}</li>`).join('')}</ul></details>` : ''}${ignored}`;
      el('vault-sync-summary').textContent = summary(review);
      const count = writes(review, chosen);
      const button = el('vault-sync-apply');
      button.disabled = count === 0;
      button.textContent = !count ? t('Nothing to bring back') : count === 1 ? t('Bring back 1 page')
        : t('Bring back {count} pages', { count });
    }

    async function read(source) {
      if (!state.activeWorldId) {
        setStatus(t('Open a saved world before bringing its vault back.'), true);
        return;
      }
      // The review is made for the world open now, and only ever applied to
      // it: a world opened while the vault is read does not take it over.
      const world = state.activeWorldId;
      const ticket = ++reading;
      owner = world;
      review = null; upload = null;
      const dialog = el('vault-sync-dialog');
      el('vault-sync-dialog-status').textContent = '';
      let picked = null;
      let preview = null;
      try {
        await track(async () => {
          setStatus(t('Reading the vault…'));
          picked = await source();
          preview = await api({ ...picked, action: picked.inbox ? 'inbox-preview' : 'preview' }, world);
        }, { control: [el('btn-vault-sync-zip'), el('btn-vault-sync-folder')], working: t('Reading…'),
             notice: { title: t('Reading the vault'), detail: t('Comparing every page with what was exported.') } });
      } catch (error) {
        if (ticket === reading) setStatus(error.message || t('The vault could not be read.'), true);
        return;
      }
      if (ticket !== reading) return;  // a later read took over
      if (state.activeWorldId !== world) {
        setStatus(t('Another world was opened while the vault was read, so nothing was compared. Choose the vault again in the world it belongs to.'), true);
        return;
      }
      upload = picked;
      review = preview;
      chosen = {};
      el('vault-sync-title').textContent = t('Bring back {name}', { name: upload.label });
      renderReview();
      setStatus(t('Review the vault’s changes before anything is written.'));
      if (!dialog.open) dialog.showModal?.();
    }

    async function apply() {
      if (!review || !upload) return;
      const status = el('vault-sync-dialog-status');
      if (state.activeWorldId !== owner) {
        // Said, not silently skipped: the button otherwise looks broken.
        status.textContent = t('This review was made for another world. Nothing was written. Open that world again, or choose the vault again here.');
        status.classList.add('is-error');
        return;
      }
      const world = owner;
      try {
        const result = await track(() => api({
          ...upload, action: upload.inbox ? 'inbox-apply' : 'apply', token: review.token, decisions: decisions(review, chosen),
        }, world), { control: el('vault-sync-apply'), working: t('Bringing it back…'), region: el('vault-sync-items'),
              notice: { title: t('Bringing the vault back'), detail: t('Lore edits redraw the Compendium; a large world takes a while.') } });
        el('vault-sync-dialog').close?.();
        const count = result.applied.length;
        setStatus(!count ? t('Nothing was brought back.') : count === 1 ? t('Brought back 1 page from {name}.', { name: upload.label })
          : t('Brought back {count} pages from {name}.', { count, name: upload.label }));
        review = null; upload = null;
        renderKept(result.status);
        await changed?.();
      } catch (error) {
        status.textContent = error.status === 409
          ? `${error.message} ${t('Choose the vault again to see its changes now.')}`
          : (error.message || t('The vault could not be brought back.'));
        status.classList.add('is-error');
      }
    }

    function renderKept(data) {
      const host = el('vault-sync-kept');
      if (!host) return;
      const pages = data?.pages || [];
      const last = data?.last_sync;
      if (!pages.length && !last && !(data?.hidden || []).length) { host.hidden = true; host.innerHTML = ''; return; }
      host.hidden = false;
      const hidden = data?.hidden || [];
      const rows = pages.map(row => `<li><span>${escapeHtml(row.page.replace(/\.md$/, ''))}</span>
        <span class="side-note">${escapeHtml(row.changes === 1 ? t('1 line change') : t('{count} line changes', { count: row.changes }))}${
          row.waiting ? ` · ${escapeHtml(t('waiting for its page'))}` : row.kept ? ` · ${escapeHtml(t('{count} kept at the foot', { count: row.kept }))}` : ''}</span>
        <button type="button" class="btn btn-ghost btn-sm" data-vault-forget="${escapeHtml(row.page)}" data-i18n="Stop keeping">Stop keeping</button></li>`);
      host.innerHTML = `${pages.length ? `<p class="side-note" data-i18n="Your vault edits kept on CartoVox’s pages, laid on them every time they are redrawn:">Your vault edits kept on CartoVox’s pages, laid on them
        every time they are redrawn:</p><ul class="vault-sync-kept-list">${rows.join('')}</ul>` : ''}${hidden.length
        ? `<p class="side-note" data-i18n="Pages you deleted in your vault, left out of it:">Pages you deleted in your vault, left out of it:</p><ul class="vault-sync-kept-list">${
          hidden.map(row => `<li><span>${escapeHtml(row.name)}</span><span class="side-note">${escapeHtml(row.page.replace(/\.md$/, ''))}</span>
          <button type="button" class="btn btn-ghost btn-sm" data-vault-unhide="${escapeHtml(row.page)}" data-i18n="Show it again">Show it again</button></li>`).join('')}</ul>` : ''}${last
        ? `<button type="button" id="btn-vault-sync-undo" class="btn btn-ghost btn-sm" data-i18n="Undo the last vault sync">Undo the last vault sync</button>` : ''}`;
    }

    async function refresh() {
      if (!state.activeWorldId) { renderKept(null); return; }
      const world = state.activeWorldId;
      try {
        const data = await api({ action: 'status' });
        if (state.activeWorldId === world) renderKept(data);
      } catch (_) { renderKept(null); }
    }

    async function keptAction(body, control, done) {
      try {
        const result = await track(() => api(body), { control, working: t('Redrawing…') });
        renderKept(result.status || result);
        setStatus(t(done));
        await changed?.();
      } catch (error) {
        setStatus(error.message || t('That did not work.'), true);
      }
    }

    function mount() {
      if (mounted) return;
      mounted = true;
      el('btn-vault-sync-zip')?.addEventListener('click', () => el('vault-sync-zip')?.click());
      el('btn-vault-sync-folder')?.addEventListener('click', () => el('vault-sync-folder')?.click());
      el('vault-sync-zip')?.addEventListener('change', event => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) read(() => fromZip(file));
      });
      el('vault-sync-folder')?.addEventListener('change', event => {
        const files = Array.from(event.target.files || []);
        event.target.value = '';
        if (files.length) read(() => fromFolder(files));
      });
      el('vault-sync-items')?.addEventListener('change', event => {
        const select = event.target.closest?.('[data-vault-choice]');
        if (!select) return;
        chosen[select.dataset.vaultChoice] = select.value;
        renderReview();
      });
      el('vault-sync-apply')?.addEventListener('click', apply);
      el('vault-sync-cancel')?.addEventListener('click', () => {
        el('vault-sync-dialog').close?.();
        setStatus(t('Nothing was written.'));
      });
      el('vault-sync-kept')?.addEventListener('click', event => {
        const forget = event.target.closest?.('[data-vault-forget]');
        const unhide = event.target.closest?.('[data-vault-unhide]');
        if (unhide) {
          keptAction({ action: 'unhide', page: unhide.dataset.vaultUnhide }, unhide,
            'That page is drawn into the vault again.');
        } else if (forget) {
          keptAction({ action: 'forget', page: forget.dataset.vaultForget }, forget,
            'That page is drawn as the world has it again; its lore edits stay.');
        } else if (event.target.closest?.('#btn-vault-sync-undo')) {
          keptAction({ action: 'undo' }, event.target, 'The last vault sync was undone.');
        }
      });
    }

    return Object.freeze({ mount, refresh, read });
  }

  return { create, vaultFiles, decisions, writes, summary, STATUS_LABELS, CHOICE_LABELS };
}));
