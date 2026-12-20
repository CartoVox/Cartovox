/* Record actions stay on the dossier. Reuse the existing map, lore and
   studio controllers, including their save and conflict handling. */
(function (root) {
  'use strict';
  const t = (key, args) => root.AtlasInterfaceLanguage.t(key, args);
  function button(parent, label, tip, run) {
    const action = document.createElement('button');
    action.type = 'button';
    action.className = 'btn btn-ghost btn-sm';
    action.textContent = t(label);
    action.title = t(tip);
    action.addEventListener('click', () => run(action));
    parent.append(action);
    return action;
  }

  function links(bar, name, target) {
    bar.classList.add('record-actions');
    if (target) button(bar, 'Related pages', 'Jump to the entries connected to this page.', () => {
      for (let p = target; p; p = p.parentElement) if (p.tagName === 'DETAILS') p.open = true;
      const first = target.querySelector('summary, button, a') || target;
      first.tabIndex = first.tabIndex < 0 ? -1 : first.tabIndex;
      first.focus({preventScroll: true});
      first.scrollIntoView({block: 'center'});
    });
    button(bar, 'Copy link', 'Copy a link to paste into your writing.', async action => {
      const text = '[[' + name + ']]';
      try {
        await navigator.clipboard.writeText(text);
        action.textContent = t('Copied');
        setTimeout(() => { action.textContent = t('Copy link'); }, 2000);
      } catch (_) {
        let field = bar.querySelector('[data-record-link]');
        if (!field) {
          field = document.createElement('input');
          field.readOnly = true;
          field.dataset.recordLink = '';
          field.setAttribute('aria-label', t('Copy link'));
          bar.append(field);
        }
        field.value = text;
        field.select();
      }
    });
  }

  function land(header, detail, neighbours) {
    const bar = document.createElement('div');
    const edit = header.querySelector('[data-land-rename]');
    const map = header.nextElementSibling;
    if (map?.classList.contains('land-detail-actions')) {
      bar.append(...map.children);
      map.remove();
    }
    if (edit) bar.append(edit);
    header.append(bar);
    links(bar, detail.name || detail.label, neighbours);
  }

  // The studio owns its dialog. A save returns only if it still belongs
  // to the originating visit and the same world is on view.
  const visits = new WeakMap();
  function visit(panel, state, entry, key) {
    if (!panel) return;
    const world = state.activeWorldId;
    const previous = visits.get(panel);
    previous?.dispose();
    const finish = () => {
      dispose();
      if (state.activeWorldId !== world || state.activeCodexView !== 'gazetteer') return;
      const bar = document.querySelector('#dossier-content [data-record-id]');
      if (bar?.dataset.recordId === entry) {
        const control = bar.querySelector('[data-record-studio="' + key + '"]');
        control?.focus();
        // At large type the studio buttons wrap onto another row. Returning
        // focus can leave just the top of the record name above the page.
        const page = bar.closest('#dossier-content');
        const header = bar.closest('header');
        if (page && header && header.offsetHeight <= page.clientHeight) {
          header.scrollIntoView({block: 'nearest'});
        }
      }
    };
    const closed = () => { if (!panel.open) finish(); };
    const event = panel.tagName === 'DIALOG' ? 'close' : 'toggle';
    function dispose() {
      panel.removeEventListener(event, closed);
      visits.delete(panel);
    }
    visits.set(panel, {world, entry, dispose});
    panel.addEventListener(event, closed);
  }
  function kept(panel, world) {
    const visit = visits.get(panel);
    if (!visit || visit.world !== world || !panel.open) return;
    root.CartovoxReading.edited(world, 'gazetteer', visit.entry);
    if (panel.tagName === 'DIALOG') panel.close();
    else panel.open = false;
  }

  function dossier(host, row, state) {
    const article = host.querySelector('.gazetteer-article');
    const bar = article?.querySelector('header .manuscript-side-page-actions');
    if (!bar) return;
    bar.dataset.recordId = row.id;
    const more = bar.querySelector('.gazetteer-more');
    const edit = more?.querySelector('[data-gazetteer-action="edit"]');
    if (edit) {
      edit.removeAttribute('role');
      edit.removeAttribute('tabindex');
      edit.className = 'btn btn-ghost btn-sm';
      bar.prepend(edit);
    }
    links(bar, row.name, article.querySelector('[data-ms-section="connected"]')
      || article.querySelector('.ms-chip[data-gazetteer-id]')?.closest('details'));
    if (more) bar.append(more);
    const studios = document.createElement('div');
    studios.className = 'record-studios';
    function studio(key, label, original, panelId, launch) {
      if (!original) return;
      const link = button(studios, label, 'Open this studio and return here after saving.', () => {
        if (launch) launch(); else original.click();
        visit(document.getElementById(panelId), state, row.id, key);
      });
      link.dataset.recordStudio = key;
    }
    const id = key => document.getElementById(key);
    if (row.kind === 'realms' && !row.ring_id) {
      const realm = state.activeWorldData?.lore?.realms?.find(item =>
        row.edit?.id ? row.edit.id === item.id : item.name === row.name);
      if (realm) for (const [key, label] of [['arms', 'Arms'], ['flags', 'Flag maker']]) {
        const original = id('btn-open-' + key);
        studio(key, label, original, 'lore-editor', () => {
          const select = id('le-realm-select');
          const option = [...select.options].find(o => o.value === realm.id || o.value === realm.name);
          if (!option) return;
          select.value = option.value;
          select.dispatchEvent(new Event('change', {bubbles:true}));
          original.click();
        });
      }
      // Succession belongs to the world's single dynasty document.
      studio('dynasty', 'Dynasty & succession', id('btn-open-dynasty'), 'dynasty-dialog');
    }
    const token = bar.querySelector('[data-gazetteer-action="token-composer"]');
    if (token) {
      token.removeAttribute('role');
      token.removeAttribute('tabindex');
      token.className = 'btn btn-ghost btn-sm';
      token.dataset.recordStudio = 'token';
      token.textContent = t('Token');
      studios.append(token);
    }
    const tongue = article.querySelector('[data-tongue-studio]');
    studio('tongue', 'Tongue studio', tongue, 'tongue-studio');
    if (studios.children.length) bar.append(studios);
  }

  // Match the whole-name substitution used by world/lore_override.py.
  // Show loaded references only. Notes and manuscript prose are never rewritten.
  function references(lore, old) {
    if (!old) return [];
    const word = /[\p{L}\p{N}_]/u;
    const hits = new Set();
    function scan(value, source = '') {
      if (typeof value === 'string') {
        let at = value.indexOf(old);
        while (at >= 0) {
          if (!word.test(value[at - 1] || '') && !word.test(value[at + old.length] || '')) {
            const snippet = value.slice(Math.max(0, at - 36), at + old.length + 36);
            hits.add(source && source !== snippet ? source + ' · ' + snippet : snippet);
            break;
          }
          at = value.indexOf(old, at + old.length);
        }
      } else if (value && typeof value === 'object') {
        const label = value.name || value.title || value.question || source;
        for (const key in value) scan(value[key], label);
      }
    }
    for (const [key, value] of Object.entries(lore || {}))
      if (!['author_notes', 'author_note_meta'].includes(key)) scan(value);
    return [...hits];
  }
  function review(parent) {
    button(parent, 'Review names', 'Check spelling conflicts and stale names in Review.', () => {
      document.getElementById('review-open').click();
      document.getElementById('review-source-naming').click();
    });
    button(parent, 'Continuity', 'Check for old names in manuscript chapters.', () => {
      document.getElementById('review-open').click();
      document.getElementById('review-source-continuity').click();
    });
  }
  function preview(form, state, input, land = false) {
    const old = input.value;
    const block = document.createElement('div');
    block.className = 'record-preview';
    const change = document.createElement('strong');
    const update = () => { change.textContent = old + ' → ' + input.value.trim(); };
    input.addEventListener('input', update);
    const list = document.createElement('ul');
    const scope = document.createElement('p');
    scope.textContent = t(land ? 'Updates the region and its map labels.' : 'Updates the name and matching references in world lore. Examples come from loaded pages.');
    const examples = land ? [old] : references(state.activeWorldData?.lore, old);
    for (const text of examples.slice(0, 8)) {
      const li = document.createElement('li');
      li.textContent = text;
      list.append(li);
    }
    const info = document.createElement('p');
    info.textContent = t('Notes and manuscript text stay as written. You can undo this rename.');
    block.append(change, scope, list, info);
    review(block);
    form.append(block);
  }

  let currentResult;
  function renamed(state, old, name) {
    const content = document.getElementById('dossier-content');
    if (!content) return;
    const group = document.createElement('div');
    group.className = 'record-rename-result';
    group.setAttribute('role', 'status');
    group.append(old + ' → ' + name);
    const undo = document.getElementById('le-undo');
    const title = undo?.getAttribute('aria-description');
    const world = state.activeWorldId;
    const view = state.activeCodexView;
    currentResult?.();
    const watch = new MutationObserver(() => {
      if (state.activeWorldId !== world || view !== state.activeCodexView
          || undo?.getAttribute('aria-description') !== title) close();
    });
    function close() {
      watch.disconnect();
      group.remove();
      currentResult = null;
    }
    currentResult = close;
    if (undo && !undo.disabled) {
      button(group, 'Undo rename', 'Restore the previous name.', () => {
        if (!undo.disabled && undo.getAttribute('aria-description') === title && state.activeWorldId === world)
          undo.click();
      });
      watch.observe(undo, {attributes:true});
    }
    watch.observe(content, {childList:true});
    review(group);
    button(group, 'Close', 'Close', close);
    content.before(group);
    root.CartovoxReading.edited(state.activeWorldId, state.activeCodexView,
      content.querySelector('[data-record-id]')?.dataset.recordId);
  }
  root.CartovoxRecords = {land, dossier, visit, kept, preview, renamed, references};
})(globalThis);
