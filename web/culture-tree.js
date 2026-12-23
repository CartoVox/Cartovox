/* Cultures and sub-languages (world/culture_tree.py, GET/PATCH culture-tree).

   A nested list, as the gazetteer's page tree is: a culture, then the
   subcultures under it, and the same for tongues and sub-languages.
   Adding one keeps it through a rebuild. Hiding one the world made takes
   it off the lists and can be undone; the simulation's file is not
   rewritten. Renders itself, because the Compendium markdown pipeline
   sanitises the buttons away. */
(function attachAtlasCultureTree(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCultureTree = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function cultureTreeModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  const FACTS = Object.freeze([
    ['demonym', 'One of them'], ['archetype', 'Archetype'], ['environment', 'Environment'],
    ['primary_hearth', 'Hearth'], ['philosophy', 'Outlook'], ['architecture', 'Architecture'],
    ['attire', 'Attire'], ['diet', 'Diet'], ['taboos', 'Taboos'], ['military', 'War'],
    ['burial', 'Burial'],
  ]);

  function create(context) {
    const request = context.fetch || globalThis.fetch?.bind(globalThis);
    let mounted = false;
    let tree = null;
    let query = '';
    let sideQuery = '';
    const collapsed = new Set();

    const worldId = () => context.state?.activeWorldId || '';
    const host = () => context.host?.() || context.document?.getElementById?.('dossier-content');

    async function call(method, body) {
      const id = worldId();
      if (!id) throw new Error(t('Open a world to edit its cultures.'));
      const response = await request(`/api/worlds/${encodeURIComponent(id)}/culture-tree`, {
        method, cache: 'no-store',
        headers: method === 'PATCH' ? { 'Content-Type': 'application/json' } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await response.json().catch(() => ({}));
      const said = sayAll(data);
      if (!response.ok) throw new Error(said.error || data.error || t('The cultures could not be read.'));
      return said;
    }

    function word(row, field, value) {
      if (!value) return '';
      if (row.authored || (field !== 'archetype' && field !== 'environment')) return value;
      return t(value);
    }

    function facts(row) {
      return FACTS.map(([field, label]) => {
        const value = word(row, field, row[field]);
        if (!value) return '';
        return `<p class="culture-tree-detail"><span>${escape(t(label))}</span> ${escape(value)}</p>`;
      }).join('');
    }

    function options(nodes, selected, emptyLabel) {
      const empty = `<option value="">${escape(t(emptyLabel))}</option>`;
      const rest = nodes.map(row => {
        const indent = row.depth ? `${'– '.repeat(row.depth)}` : '';
        const mark = row.id === selected ? ' selected' : '';
        return `<option value="${escape(row.id)}"${mark}>${escape(indent + row.name)}</option>`;
      }).join('');
      return empty + rest;
    }

    function nodeMatches(row, needle) {
      if (!needle) return true;
      return [row.name, row.demonym, row.archetype, row.environment,
        row.primary_hearth, row.philosophy, row.note, row.kind_label]
        .some(value => String(value || '').toLowerCase().includes(needle));
    }

    function visibleIds(nodes, needle) {
      const byId = new Map(nodes.map(row => [row.id, row]));
      const keep = new Set();
      for (const row of nodes) {
        if (!nodeMatches(row, needle)) continue;
        let at = row;
        while (at && !keep.has(at.id)) {
          keep.add(at.id);
          at = at.parent ? byId.get(at.parent) : null;
        }
      }
      return keep;
    }

    function nodeHtml(row, children, kind, searching) {
      const subLabel = kind === 'cultures' ? 'Add a subculture' : 'Add a sub-language';
      const hide = row.authored
        ? `<button type="button" data-${kind === 'cultures' ? 'culture' : 'language'}-remove="${escape(row.id)}">${escape(t('Remove'))}</button>`
        : `<button type="button" data-${kind === 'cultures' ? 'culture' : 'language'}-hide="${escape(row.id)}">${escape(t('Hide'))}</button>`;
      const prefix = kind === 'cultures' ? 'culture' : 'language';
      const badge = row.authored ? `<p class="culture-tree-meta">${escape(t('Written by you'))}</p>` : '';
      const nested = children.length ? `<ul class="culture-tree-children" role="group">${children.join('')}</ul>` : '';
      const open = searching || !collapsed.has(row.id);
      return `<li class="culture-tree-branch" role="treeitem" aria-expanded="${open ? 'true' : 'false'}">
        <div class="culture-tree-node${row.authored ? ' is-authored' : ''}">
          <div class="culture-tree-row">
            <button type="button" class="culture-tree-toggle" data-tree-toggle="${escape(row.id)}" aria-expanded="${open ? 'true' : 'false'}" aria-label="${escape(t(open ? 'Collapse {name}' : 'Expand {name}', { name: row.name }))}">
              <span class="culture-tree-chevron" aria-hidden="true"></span>
              <span class="culture-tree-name">${escape(row.name)}</span>
            </button>
            ${badge}
          </div>
          <div class="culture-tree-body"${open ? '' : ' hidden'}>
            ${facts(row)}
            <div class="culture-tree-actions">
              <button type="button" data-${prefix}-sub="${escape(row.id)}" data-${prefix}-sub-name="${escape(row.name)}">${escape(t(subLabel))}</button>
              ${hide}
            </div>
          </div>
        </div>
        ${open ? nested : ''}</li>`;
    }

    function listHtml(nodes, kind) {
      const needle = String(query || '').trim().toLowerCase();
      const keep = needle ? visibleIds(nodes, needle) : null;
      const shown = keep ? nodes.filter(row => keep.has(row.id)) : nodes;
      const ids = new Set(shown.map(row => row.id));
      const byParent = new Map();
      for (const row of shown) {
        const parent = row.parent && ids.has(row.parent) ? row.parent : '';
        if (!byParent.has(parent)) byParent.set(parent, []);
        byParent.get(parent).push(row);
      }
      const branch = row => nodeHtml(row, (byParent.get(row.id) || []).map(branch), kind, Boolean(needle));
      const roots = byParent.get('') || [];
      if (!roots.length) return '';
      return `<ul class="culture-tree" role="tree">${roots.map(branch).join('')}</ul>`;
    }

    function hiddenHtml(rows, kind) {
      const prefix = kind === 'cultures' ? 'culture' : 'language';
      if (!rows.length) return `<p class="culture-tree-detail">${escape(t('Nothing is hidden.'))}</p>`;
      return `<ul class="culture-tree-hidden">${rows.map(row => `<li>
        <span class="culture-tree-name">${escape(row.name)}</span>
        <button type="button" data-${prefix}-restore="${escape(row.id)}">${escape(t('Bring back'))}</button>
        </li>`).join('')}</ul>`;
    }

    function drawLists() {
      const page = host();
      if (!page || !tree) return;
      const needle = String(query || '').trim().toLowerCase();
      for (const kind of ['cultures', 'languages']) {
        const slot = page.querySelector?.(`[data-culture-list="${kind}"]`);
        if (!slot) continue;
        const nodes = tree[kind]?.nodes || [];
        const empty = needle && !visibleIds(nodes, needle).size;
        slot.innerHTML = listHtml(nodes, kind)
          || (empty ? `<p class="culture-tree-lead">${escape(t('Nothing matches that.'))}</p>` : '');
      }
    }

    function renderTree(shown) {
      tree = shown;
      const page = host();
      if (!page) return;
      const incoming = String(context.state?.codexSearchQuery || '');
      if (incoming !== sideQuery) {
        sideQuery = incoming;
        query = incoming;
      }
      const cultures = shown.cultures || { nodes: [], hidden: [] };
      const languages = shown.languages || { nodes: [], hidden: [] };
      page.innerHTML = `<section class="culture-tree-page">
        <h2>${escape(t('Culture tree'))}</h2>
        <p class="culture-tree-lead">${escape(t('A culture you add stays through a rebuild. Hiding a culture the world made takes it off the lists, and you can bring it back. The world that made it is left as it was.'))}</p>
        <div class="culture-tree-tools" role="group" aria-label="${escape(t('Filter cultures and languages'))}">
          <label class="culture-tree-search"><span>${escape(t('Filter cultures and languages'))}</span>
            <input type="search" data-culture-tree-search value="${escape(query)}" placeholder="Type to filter…" aria-label="Filter cultures and languages" autocomplete="off" data-i18n-attrs="placeholder aria-label"></label>
          <button type="button" data-tree-fold="open">${escape(t('Expand all groups'))}</button>
          <button type="button" data-tree-fold="close">${escape(t('Collapse all groups'))}</button>
        </div>
        <form class="culture-tree-form" data-culture-form>
          <label><span>${escape(t('Name'))}</span><input name="name" maxlength="120" required autocomplete="off"></label>
          <label><span>${escape(t('One of them'))}</span><input name="demonym" maxlength="120" autocomplete="off"></label>
          <label><span>${escape(t('Note'))}</span><textarea name="note" maxlength="2000" rows="3"></textarea></label>
          <label><span>${escape(t('Add a subculture'))}</span>
            <select data-tip="Choose where the new entry belongs in the tree." name="parent">${options(cultures.nodes, '', 'A culture of its own')}</select></label>
          <button type="submit" data-tip="Add the named entry at the selected place in the tree.">${escape(t('Add a culture'))}</button>
        </form>
        <div data-culture-list="cultures">${listHtml(cultures.nodes, 'cultures')}</div>
        <h3>${escape(t('Hidden cultures'))}</h3>
        ${hiddenHtml(cultures.hidden, 'cultures')}
        <h2>${escape(t('Language tree'))}</h2>
        <p class="culture-tree-lead">${escape(t('A sub-language belongs to a tongue. Choose it at the top of the tongue studio to write its grammar.'))}</p>
        <form class="culture-tree-form" data-language-form>
          <label><span>${escape(t('Name'))}</span><input name="name" maxlength="120" required autocomplete="off"></label>
          <label><span>${escape(t('Note'))}</span><textarea name="note" maxlength="2000" rows="3"></textarea></label>
          <label><span>${escape(t('Under a tongue'))}</span>
            <select data-tip="Choose where the new entry belongs in the tree." name="parent" required>${options(languages.nodes, '', 'Under a tongue')}</select></label>
          <button type="submit" data-tip="Add the named entry at the selected place in the tree.">${escape(t('Add a sub-language'))}</button>
        </form>
        <div data-culture-list="languages">${listHtml(languages.nodes, 'languages')}</div>
        <h3>${escape(t('Hidden languages'))}</h3>
        ${hiddenHtml(languages.hidden, 'languages')}
        <p class="culture-tree-status" role="status"></p>
      </section>`;
      drawLists();
      if (shown.status) say(shown.status);
    }

    function say(text) {
      const line = host()?.querySelector?.('.culture-tree-status');
      if (line) line.textContent = text || '';
      if (text) context.announce?.('completed', text);
    }

    async function render() {
      const page = host();
      if (!page) return;
      if (!worldId()) {
        page.innerHTML = `<p class="culture-tree-lead">${escape(t('Open a world to edit its cultures.'))}</p>`;
        return;
      }
      page.setAttribute('aria-busy', 'true');
      page.innerHTML = `<p class="culture-tree-lead">${escape(t('Reading the cultures…'))}</p>`;
      try {
        renderTree(await call('GET'));
      } catch (error) {
        page.innerHTML = `<p class="culture-tree-lead" role="alert">${escape(error.message || t('The cultures could not be read.'))}</p>`;
      } finally {
        page.removeAttribute('aria-busy');
      }
    }

    async function act(body) {
      try {
        renderTree(await call('PATCH', body));
      } catch (error) {
        say(error.message || t('The cultures could not be read.'));
      }
    }

    /* An author's own goes for good, unlike a world's that is hidden. */
    async function remove(action, kind, id) {
      const name = (tree?.[kind]?.nodes || []).find(row => row.id === id)?.name || '';
      if (context.requestConfirmation && !await context.requestConfirmation({
        title: t('Delete {name}? This cannot be undone.', { name }), confirmLabel: t('Remove') })) return;
      act({ action, id });
    }

    function onSubmit(event) {
      const form = event.target;
      if (!form?.matches?.('[data-culture-form], [data-language-form]')) return;
      event.preventDefault();
      const data = new FormData(form);
      const name = String(data.get('name') || '').trim();
      if (!name) {
        say(t('Give it a name.'));
        return;
      }
      if (form.matches('[data-culture-form]')) {
        act({ action: 'add-culture', name, demonym: String(data.get('demonym') || ''),
          note: String(data.get('note') || ''), parent: String(data.get('parent') || '') });
        return;
      }
      const parent = String(data.get('parent') || '');
      if (!parent) {
        say(t('Choose a tongue or a sub-language.'));
        return;
      }
      act({ action: 'add-language', name, note: String(data.get('note') || ''), parent });
    }

    function onClick(event) {
      const button = event.target?.closest?.('button');
      if (!button || !host()?.contains?.(button)) return;
      const pick = (name) => button.getAttribute(name);
      const toggle = pick('data-tree-toggle');
      if (toggle) {
        if (query) {
          query = '';
          const search = host()?.querySelector?.('[data-culture-tree-search]');
          if (search) search.value = '';
        }
        if (collapsed.has(toggle)) collapsed.delete(toggle);
        else collapsed.add(toggle);
        drawLists();
        [...(host()?.querySelectorAll?.('[data-tree-toggle]') || [])]
          .find(node => node.dataset.treeToggle === toggle)?.focus?.();
        return;
      }
      const fold = pick('data-tree-fold');
      if (fold) {
        const ids = ['cultures', 'languages'].flatMap(kind => (tree?.[kind]?.nodes || []).map(row => row.id));
        collapsed.clear();
        if (fold === 'close') ids.forEach(id => collapsed.add(id));
        drawLists();
        return;
      }
      const cultureSub = pick('data-culture-sub');
      const languageSub = pick('data-language-sub');
      if (cultureSub || languageSub) {
        const form = host().querySelector(cultureSub ? '[data-culture-form]' : '[data-language-form]');
        const select = form?.querySelector('[name="parent"]');
        const input = form?.querySelector('[name="name"]');
        if (select) select.value = cultureSub || languageSub;
        input?.focus();
        return;
      }
      const cultureHide = pick('data-culture-hide');
      const cultureRestore = pick('data-culture-restore');
      const cultureRemove = pick('data-culture-remove');
      const languageHide = pick('data-language-hide');
      const languageRestore = pick('data-language-restore');
      const languageRemove = pick('data-language-remove');
      if (cultureHide) act({ action: 'hide-culture', id: cultureHide });
      else if (cultureRestore) act({ action: 'restore-culture', id: cultureRestore });
      else if (cultureRemove) remove('remove-culture', 'cultures', cultureRemove);
      else if (languageHide) act({ action: 'hide-language', id: languageHide });
      else if (languageRestore) act({ action: 'restore-language', id: languageRestore });
      else if (languageRemove) remove('remove-language', 'languages', languageRemove);
    }

    function onInput(event) {
      if (!event.target?.matches?.('[data-culture-tree-search]')) return;
      query = String(event.target.value || '');
      drawLists();
    }

    function init() {
      if (mounted) return;
      mounted = true;
      const page = host();
      page?.addEventListener('submit', onSubmit);
      page?.addEventListener('click', onClick);
      page?.addEventListener('input', onInput);
    }

    return { init, render };
  }

  return { create };
}));
