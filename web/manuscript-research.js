/* Manuscript research: the book's shelf of pictures, PDFs and clippings.

   Scrivener's binder keeps a Research folder beside the Draft; this is
   that folder (world/manuscript/research.py). The shelf is listed in the
   Draft tab, under Ideas; an item opens beside the chapter, where the
   second chapter of a split would stand, and a `[[Title]]` link in the
   prose reaches it as it reaches any vault page. Nothing on the shelf
   goes into an export. */
(function attachAtlasManuscriptResearch(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptResearch = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptResearchModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const ACCEPT = '.png,.jpg,.jpeg,.gif,.webp,.pdf,image/png,image/jpeg,image/gif,image/webp,application/pdf';
  const MAX_FILE_BYTES = 8 * 1024 * 1024;

  /* The shelf item a link or a path names: by its world path or its title. */
  function findItem(book, target) {
    const wanted = String(target || '').trim().replace(/\.(md|png|jpe?g|gif|webp|pdf)$/i, '').toLocaleLowerCase();
    return (book?.research || []).find(row => row.path === target || row.title.toLocaleLowerCase() === wanted
      || row.path.toLocaleLowerCase().replace(/\.[a-z]+$/, '') === wanted) || null;
  }

  function create(ctx) {
    const { view, editor, hub, deps, el, listen } = ctx;
    const { escapeHtml, announceInteraction, requestConfirmation, requestTextInput, FileReaderClass } = deps;
    const doc = deps.document;
    const runCommand = (...args) => hub.runCommand(...args);
    const currentBook = () => hub.currentBook?.() || null;
    // The item open beside the chapter, and a clipping's words being typed.
    view.research = null;
    let clippingTimer = null;
    const edits = new Map();
    globalThis.CartoVoxClose?.watch('clippings', () => edits.size && 'Research clippings in Write',
      () => {
        if (clippingTimer) deps.cancel(clippingTimer);
        clippingTimer = null;
        return Promise.all([...edits.values()].map(saveClipping));
      });

    const fileUrl = row => `/api/worlds/${encodeURIComponent(view.worldId)}/file/${row.path.split('/').map(encodeURIComponent).join('/')}`;

    /* The shelf's section in the Draft tab, made once beside Ideas. */
    function section() {
      let box = el('manuscript-research');
      if (box) return typeof box.querySelector === 'function' ? box : null;
      const draft = el('manuscript-side-draft');
      if (!draft || typeof doc.createElement !== 'function') return null;
      box = doc.createElement('section');
      if (typeof box?.querySelector !== 'function') return null;
      box.id = 'manuscript-research';
      box.setAttribute('aria-labelledby', 'manuscript-research-title');
      box.innerHTML = `<div class="manuscript-scenes-head"><h3 id="manuscript-research-title">${escapeHtml(t('Research'))}</h3>
          <span class="ms-research-add" data-disabled-hint="Start a book with New book first.">
            <button type="button" class="btn btn-ghost btn-sm" data-research-file title="${escapeHtml(t('Add a picture, a PDF or a text file to this book’s research shelf'))}">${escapeHtml(t('＋ File'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-research-clip title="${escapeHtml(t('Add a passage, notes or a quotation as a clipping'))}">${escapeHtml(t('＋ Clipping'))}</button>
          </span></div>
        <p class="manuscript-side-lead">${escapeHtml(t('Pictures, PDFs and clippings for this book. Open one beside the chapter, or link it with [[its title]]. Research never appears in exports.'))}</p>
        <input type="file" data-research-input accept="${ACCEPT}" hidden aria-label="${escapeHtml(t('Add research files'))}" multiple>
        <ol class="ms-draft-list ms-research-list" data-research-list data-disabled-hint="Open a chapter first."></ol>`;
      const ideas = el('manuscript-ideas-title')?.closest?.('section');
      if (ideas?.nextSibling) draft.insertBefore(box, ideas.nextSibling); else draft.appendChild(box);
      listen(box, 'click', onShelfClick);
      listen(box.querySelector('[data-research-input]'), 'change', onFiles);
      return box;
    }

    function kindLabel(kind) {
      return kind === 'image' ? t('Picture') : kind === 'pdf' ? t('PDF') : t('Clipping');
    }

    function renderResearch() {
      const box = section();
      const book = currentBook();
      if (!box) return;
      for (const selector of ['[data-research-file]', '[data-research-clip]']) {
        const button = box.querySelector(selector);
        if (button) button.disabled = !book;
      }
      const list = box.querySelector('[data-research-list]');
      if (!list) return;
      const rows = book?.research || [];
      const held = list.contains?.(doc.activeElement) ? doc.activeElement : null;
      const mark = held ? [...held.attributes].find(({ name }) => name.startsWith('data-research-')) : null;
      // Link, Rename and Remove read the same on every row: each is described by its item's title.
      list.innerHTML = rows.length ? rows.map((row, index) => `<li class="ms-research-item${view.research?.file === row.file ? ' active' : ''}">
          <button type="button" class="ms-research-open" data-research-open="${escapeHtml(row.file)}"><strong id="ms-research-title-${index}">${escapeHtml(row.title)}</strong><small>${escapeHtml(kindLabel(row.kind))}</small></button>
          <span class="ms-research-tools">
            <button type="button" class="btn btn-ghost btn-sm" data-research-link="${escapeHtml(row.file)}" aria-describedby="ms-research-title-${index}" title="${escapeHtml(t('Link it from the chapter at the cursor, as [[its title]]'))}"${view.chapter ? '' : ' disabled'}>${escapeHtml(t('Link'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-research-rename="${escapeHtml(row.file)}" aria-describedby="ms-research-title-${index}">${escapeHtml(t('Rename'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-research-remove="${escapeHtml(row.file)}" aria-describedby="ms-research-title-${index}">${escapeHtml(t('Remove'))}</button>
          </span></li>`).join('')
        : `<li class="manuscript-scene-empty">${escapeHtml(t('No research yet. Add a picture, a PDF or a clipping.'))}</li>`;
      // The same button again, else (an item removed) the shelf's first item or its ＋ File.
      if (held && !held.isConnected) {
        const twin = mark && [...list.querySelectorAll(`[${mark.name}]`)].find(node => node.getAttribute(mark.name) === mark.value);
        (twin || list.querySelector('[data-research-open]') || box.querySelector('[data-research-file]'))?.focus?.();
      }
      renderViewer();
    }

    /* The open item beside the chapter, in the beside pane's place. */
    function viewer() {
      let box = el('manuscript-research-viewer');
      if (box) return box.classList ? box : null;
      const beside = el('manuscript-beside-pane');
      if (!beside?.parentNode || typeof doc.createElement !== 'function') return null;
      box = doc.createElement('div');
      if (!box?.classList || typeof box.setAttribute !== 'function') return null;
      box.id = 'manuscript-research-viewer';
      box.className = 'manuscript-beside-pane manuscript-research-viewer hidden';
      box.setAttribute('role', 'region');
      box.setAttribute('aria-label', t('Research beside the chapter'));
      beside.parentNode.insertBefore(box, beside.nextSibling);
      listen(box, 'click', onViewerClick);
      listen(box, 'input', onClippingInput);
      return box;
    }

    function renderViewer() {
      const row = view.research && findItem(currentBook(), view.research.path);
      if (view.research && !row) view.research = null;
      const box = viewer();
      if (box) {
        box.classList.toggle('hidden', !row);
        if (row && box.dataset.shown !== row.path) {
          box.dataset.shown = row.path;
          const body = row.kind === 'image'
            ? `<img class="ms-research-picture" src="${escapeHtml(fileUrl(row))}" alt="${escapeHtml(row.title)}">`
            : row.kind === 'pdf'
              ? `<iframe class="ms-research-pdf" src="${escapeHtml(fileUrl(row))}" title="${escapeHtml(row.title)}"></iframe>`
              : `<textarea class="ms-research-clipping" data-research-text="${escapeHtml(row.file)}" maxlength="100000" aria-label="${escapeHtml(t('Clipping text'))}" spellcheck="true"></textarea>`;
          box.innerHTML = `<div class="manuscript-pane-head ms-research-head"><strong>${escapeHtml(row.title)}</strong><small>${escapeHtml(kindLabel(row.kind))}</small>
              <button type="button" class="btn btn-ghost btn-sm" data-research-link="${escapeHtml(row.file)}" title="${escapeHtml(t('Link it from the chapter at the cursor, as [[its title]]'))}"${view.chapter ? '' : ' disabled'}>${escapeHtml(t('Link'))}</button>
              <button type="button" class="icon-btn" data-panel-close aria-label="${escapeHtml(t('Close research'))}" data-research-close>×</button></div>
            <div class="ms-research-body">${body}</div>`;
          if (row.kind === 'text') loadClipping(row);
        }
      }
      // The desk splits for an item as it does for a chapter beside.
      hub.renderPaneHeads?.();
    }

    async function loadClipping(row) {
      let text = '';
      try {
        const response = await deps.request(fileUrl(row));
        text = response.ok ? await response.text() : '';
      } catch (error) {
        text = '';
      }
      const field = viewer()?.querySelector('[data-research-text]');
      if (field && field.dataset.researchText === row.file) field.value = text.replace(/\n$/, '');
    }

    function openResearch(target) {
      const row = findItem(currentBook(), target);
      if (!row) return false;
      // A chapter open beside gives way to the item; it was saved as it was typed.
      if (hub.isSplit?.()) hub.closeBeside?.();
      view.research = { path: row.path, file: row.file };
      // On a narrow window the panel would lie over the item: it steps aside.
      if (deps.window?.matchMedia?.('(max-width: 1099px)').matches) hub.setSideOpen?.(false);
      hub.makeRoomForBeside?.();
      renderResearch();
      return true;
    }

    function closeResearch() {
      if (!view.research) return;
      flushClipping();
      const { file } = view.research;
      const box = el('manuscript-research-viewer');
      const inside = Boolean(box?.contains?.(doc.activeElement));
      view.research = null;
      if (box) delete box.dataset.shown;
      renderResearch();
      // Closed from the item beside: back to it on the shelf.
      if (inside) {
        [...(section()?.querySelectorAll?.('[data-research-open]') || [])]
          .find(node => node.dataset.researchOpen === file)?.focus?.();
      }
    }

    const researchOpen = () => Boolean(view.research);

    function readFile(file) {
      return new Promise((resolve, reject) => {
        if (!FileReaderClass) { reject(new Error(t('This browser cannot read local files.'))); return; }
        const reader = new FileReaderClass();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error(t('The file could not be read.')));
        reader.readAsDataURL(file);
      });
    }

    async function onFiles(event) {
      const input = event?.target;
      const book = currentBook();
      const files = Array.from(input?.files || []);
      if (input) input.value = '';
      if (!book) return;
      for (const file of files) {
        if (file.size > MAX_FILE_BYTES) {
          announceInteraction('failed', t('Research not added'), t('{name} is larger than 8 MiB.', { name: file.name }));
          continue;
        }
        let data;
        try {
          data = await readFile(file);
        } catch (error) {
          announceInteraction('failed', t('Research not added'), error.message);
          continue;
        }
        const result = await runCommand({ action: 'add_research', book: book.id, name: file.name, data });
        if (result?.research) {
          hub.forgetLinkTargets?.();
          announceInteraction('completed', t('Research added'), t('{title} is on the book’s research shelf.', { title: result.research.title }));
        }
      }
      renderResearch();
    }

    /* A picture put on the shelf for a chapter's heading; its row, or null. */
    async function addPicture(file) {
      const book = currentBook();
      if (!book || !file) return null;
      if (file.size > MAX_FILE_BYTES) {
        announceInteraction('failed', t('Research not added'), t('{name} is larger than 8 MiB.', { name: file.name }));
        return null;
      }
      let data;
      try {
        data = await readFile(file);
      } catch (error) {
        announceInteraction('failed', t('Research not added'), error.message);
        return null;
      }
      const result = await runCommand({ action: 'add_research', book: book.id, name: file.name, data });
      if (!result?.research) return null;
      hub.forgetLinkTargets?.();
      renderResearch();
      return result.research;
    }

    async function addClipping() {
      const book = currentBook();
      if (!book) return null;
      const title = await requestTextInput({ title: t('New clipping'), description: t('Title'), confirmLabel: t('Next') });
      if (!title) return null;
      const text = await requestTextInput({ title: t('New clipping'), description: t('A passage, notes or a quotation'),
        confirmLabel: t('Add clipping'), multiline: true });
      if (!text) return null;
      const result = await runCommand({ action: 'add_research', book: book.id, title, text });
      if (!result?.research) return null;
      hub.forgetLinkTargets?.();
      openResearch(result.research.path);
      return result.research;
    }

    async function renameItem(file) {
      const book = currentBook();
      const row = (book?.research || []).find(item => item.file === file);
      if (!row) return null;
      const title = await requestTextInput({ title: t('Rename research'), description: t('Title'), initial: row.title, confirmLabel: t('Rename') });
      if (!title || title === row.title) return null;
      const result = await runCommand({ action: 'rename_research', book: book.id, file, title });
      if (result?.research) {
        hub.forgetLinkTargets?.();
        if (view.research?.file === file) view.research = { path: result.research.path, file: result.research.file };
        // The server moved every heading picture on to the new name.
        followOpenChapter(`research/${file}`, `research/${result.research.file}`);
        renderResearch();
      }
      return result;
    }

    // The chapters that open under a shelf picture, as a heading or Part picture.
    function picturedChapters(book, file) {
      const ref = `research/${file}`;
      return (book?.chapters || []).filter(row => row.heading_image === ref || row.part_image === ref);
    }

    // The open chapter's card still holds the picture's old name: the Plan
    // tab shows it and saves it back, so it follows the shelf too.
    function followOpenChapter(before, after) {
      const chapter = view.chapter;
      if (!chapter || before === after) return;
      let moved = false;
      for (const key of ['heading_image', 'part_image']) {
        if (chapter[key] === before) {
          chapter[key] = after;
          moved = true;
        }
      }
      if (!moved) return;
      hub.renderPlanArt?.();
      if (view.reading) hub.buildReadView?.();
    }

    async function removeItem(file) {
      const book = currentBook();
      const row = (book?.research || []).find(item => item.file === file);
      if (!row) return null;
      const pictured = picturedChapters(book, file).map(chapter => chapter.title).join(', ');
      let description = t('The file is taken off the shelf and deleted from the book’s folder. Links to it in the chapters stay, unresolved.');
      if (pictured) description += ` ${t('Chapters that open under it lose their picture: {chapters}.', { chapters: pictured })}`;
      const confirmed = await requestConfirmation({
        eyebrow: t('Research'), title: t('Remove {title}?', { title: row.title }),
        description, confirmLabel: t('Remove'),
      });
      if (!confirmed) return null;
      if (view.research?.file === file) closeResearch();
      const result = await runCommand({ action: 'delete_research', book: book.id, file });
      hub.forgetLinkTargets?.();
      const lost = result?.research?.lost_pictures || [];
      if (lost.length) {
        followOpenChapter(`research/${file}`, '');
        const chapters = [...new Set(lost.map(chapter => chapter.title))].join(', ');
        announceInteraction('completed', t('{title} removed', { title: row.title }),
          t('Chapters that lost their picture: {chapters}.', { chapters }));
      }
      renderResearch();
      return result;
    }

    function insertLink(file) {
      const row = (currentBook()?.research || []).find(item => item.file === file);
      if (!row || !view.chapter) return false;
      editor.surface?.insertText?.(`[[${row.title}]]`);
      return true;
    }

    // A clipping saves a moment after the author stops typing, and on close.
    function onClippingInput(event) {
      if (!event?.target?.dataset?.researchText) return;
      const field = event.target;
      const edit = {field, file: field.dataset.researchText, text: field.value,
        world: view.worldId, book: currentBook()?.id};
      if (clippingTimer) deps.cancel(clippingTimer);
      edits.set(field, edit);
      clippingTimer = deps.schedule(() => { clippingTimer = null; saveClipping(edit); }, 800);
    }

    function flushClipping() {
      if (!clippingTimer) return;
      deps.cancel(clippingTimer);
      clippingTimer = null;
      const field = el('manuscript-research-viewer')?.querySelector('[data-research-text]');
      if (edits.has(field)) saveClipping(edits.get(field));
    }

    async function saveClipping(edit) {
      if (edit.task) return edit.task;
      if (edit.world !== view.worldId || !edit.book || !edit.text.trim()) return;
      edit.task = runCommand({ action: 'set_clipping', book: edit.book, file: edit.file, text: edit.text });
      try {
        if (await edit.task && edits.get(edit.field) === edit) edits.delete(edit.field);
      } finally { edit.task = null; }
    }

    function onShelfClick(event) {
      const target = event?.target;
      if (target?.closest?.('[data-research-file]')) { section()?.querySelector('[data-research-input]')?.click?.(); return; }
      if (target?.closest?.('[data-research-clip]')) { addClipping(); return; }
      const open = target?.closest?.('[data-research-open]');
      if (open) { const row = (currentBook()?.research || []).find(item => item.file === open.dataset.researchOpen); if (row) openResearch(row.path); return; }
      const link = target?.closest?.('[data-research-link]');
      if (link) { insertLink(link.dataset.researchLink); return; }
      const rename = target?.closest?.('[data-research-rename]');
      if (rename) { renameItem(rename.dataset.researchRename); return; }
      const remove = target?.closest?.('[data-research-remove]');
      if (remove) removeItem(remove.dataset.researchRemove);
    }

    function onViewerClick(event) {
      if (event?.target?.closest?.('[data-research-close]')) { closeResearch(); return; }
      const link = event?.target?.closest?.('[data-research-link]');
      if (link) insertLink(link.dataset.researchLink);
    }

    function dispose() {
      if (clippingTimer) { deps.cancel(clippingTimer); clippingTimer = null; }
    }

    const researchApi = { renderResearch, openResearch, closeResearch, researchOpen, addResearchPicture: addPicture, findResearch: target => findItem(currentBook(), target), disposeResearch: dispose };
    Object.assign(hub, researchApi);
    return researchApi;
  }

  return Object.freeze({ create, findItem });
}));
