/* Explicit, draft-only writing tools shared by the Compendium's editors. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLoreWritingTools = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function templates({document: doc, text, category, changed, api, active}) {
    const el = (tag, label, attrs = {}) => {
      const node = doc.createElement(tag);
      if (label != null) node.textContent = label;
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      return node;
    };
    const panel = el('details', null, {class: 'lore-writing-tools lore-template-tools'});
    panel.append(el('summary', 'Templates'));
    panel.append(el('p', 'Reuse prompts for an entry. Existing text stays; a template is appended. Choose scope for each new entry.', {class: 'side-note'}));
    const pick = el('select', null, {'aria-label': 'Entry template'});
    const preview = el('pre', '', {class: 'lore-template-preview', 'aria-label': 'Template preview'});
    const status = el('p', '', {role: 'status', 'aria-live': 'polite'});
    const use = el('button', 'Use template', {type: 'button', class: 'btn btn-ghost btn-sm'});
    const name = el('input', null, {type: 'text', maxlength: '120', placeholder: 'My entry prompts', 'aria-label': 'New template name'});
    const save = el('button', 'Save text as template', {type: 'button', class: 'btn btn-ghost btn-sm'});
    const remove = el('button', 'Remove selected template', {type: 'button', class: 'btn btn-ghost btn-sm'});
    const confirm = el('button', 'Confirm template removal', {type: 'button', class: 'btn btn-ghost btn-sm'});
    confirm.hidden = true;
    const buttons = el('div', null, {class: 'btn-row'});
    buttons.append(use, remove, confirm);
    panel.append(pick, preview, buttons, name, save, status);
    let data = null, loading = false;
    const selected = () => data?.templates?.find(row => row.id === pick.value);
    function sync() {
      preview.textContent = selected()?.text || '';
      use.disabled = loading || !selected();
      save.disabled = loading || !data;
      remove.hidden = !selected()?.custom;
      remove.disabled = loading;
      confirm.hidden = true;
      pick.disabled = loading || !data;
    }
    function list(value, chosen = '') {
      data = value;
      pick.replaceChildren(el('option', 'Choose a template…', {value: ''}));
      for (const row of data.templates) pick.append(el('option', `${row.name}${row.custom ? ' (yours)' : ''}`, {value: row.id}));
      pick.value = chosen;
    }
    async function run(body, success) {
      if (loading || !active()) return;
      loading = true;
      status.textContent = 'Reading templates…';
      sync();
      try {
        const value = await api(body);
        if (!active()) return;
        list(value, value.saved || pick.value);
        status.textContent = success;
      } catch (error) {
        if (active()) status.textContent = error.message;
      } finally { loading = false; if (active()) sync(); }
    }
    pick.addEventListener('change', sync);
    panel.addEventListener('toggle', () => {
      if (panel.open && !loading) run({action: 'templates'}, 'Templates ready.');
    });
    use.addEventListener('click', () => {
      if (!active() || loading || !selected()) return;
      const row = selected();
      text.value = `${text.value}${text.value.trim() ? '\n\n' : ''}${row.text}`;
      category.value = row.category;
      changed();
      status.textContent = `${row.name} prompts added to the draft. Save the entry when ready.`;
      text.focus();
    });
    save.addEventListener('click', () => {
      if (!name.value.trim() || !text.value.trim()) {
        status.textContent = 'Give the template a name and write its prompts first.';
        return;
      }
      run({action: 'template-change', revision: data?.revision, name: name.value,
           category: category.value, text: text.value}, 'Template saved in this world’s Compendium.');
    });
    remove.addEventListener('click', () => { confirm.hidden = false; });
    confirm.addEventListener('click', () => run({action: 'template-change', revision: data?.revision,
      operation: 'delete', template: pick.value}, 'Template removed. Your draft stays.'));
    sync();
    return panel;
  }

  function links({document: doc, text, changed, api, active, exclude = '', title = () => ''}) {
    const el = (tag, label, attrs = {}) => {
      const node = doc.createElement(tag);
      if (label != null) node.textContent = label;
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      return node;
    };
    const panel = el('details', null, {class: 'lore-writing-tools lore-link-tools'});
    panel.append(el('summary', 'Wiki links'));
    panel.append(el('p', 'Find unique names from this world and your lore. Review before changing the draft; existing links, code, headings, and ambiguous names stay.', {class: 'side-note'}));
    const find = el('button', 'Find wiki links', {type: 'button', class: 'btn btn-ghost btn-sm'});
    const apply = el('button', 'Apply reviewed links', {type: 'button', class: 'btn btn-ghost btn-sm'});
    const undo = el('button', 'Undo link insertions', {type: 'button', class: 'btn btn-ghost btn-sm'});
    const status = el('p', '', {role: 'status', 'aria-live': 'polite'});
    const list = el('ul', null, {'aria-label': 'Proposed wiki links'});
    const preview = el('pre', '', {class: 'lore-template-preview', 'aria-label': 'Linked draft preview'});
    const row = el('div', null, {class: 'btn-row'});
    row.append(find, apply, undo);
    panel.append(row, status, list, preview);
    let loading = false, reviewed = null, source = '', sourceTitle = '', previous = null;
    function sync() {
      find.disabled = loading;
      apply.disabled = loading || !reviewed?.changes?.length || source !== text.value || sourceTitle !== title();
      undo.disabled = loading || !previous || text.value !== previous.after;
    }
    text.addEventListener('input', () => {
      if (reviewed && source !== text.value) status.textContent = 'Draft changed. Find wiki links again before applying.';
      sync();
    });
    find.addEventListener('click', async () => {
      if (loading || !active()) return;
      loading = true; reviewed = null;
      source = text.value; sourceTitle = title();
      status.textContent = 'Finding names…';
      list.replaceChildren(); preview.textContent = ''; sync();
      try {
        const value = await api({action: 'link-preview', text: source, exclude, title: sourceTitle});
        if (!active()) return;
        if (source !== text.value || sourceTitle !== title()) {
          status.textContent = 'Draft changed. Find wiki links again before applying.';
          return;
        }
        reviewed = value;
        const limit = value.limit === 'size' ? ' The page is near its text limit; shorten it before adding more links.'
          : value.limited ? ' Showing the first 200 links; apply, then find links again to review more.' : '';
        status.textContent = `${value.changes.length} link${value.changes.length === 1 ? '' : 's'} proposed. ${value.ambiguous} ambiguous mention${value.ambiguous === 1 ? '' : 's'} left alone.${limit} Your draft has not changed.`;
        // Repeated mentions are counted without filling the review with
        // identical rows. The full draft below shows every insertion.
        const grouped = new Map();
        for (const change of value.changes) {
          const key = change.after;
          const item = grouped.get(key) || {...change, count: 0};
          item.count += 1; grouped.set(key, item);
        }
        for (const item of grouped.values()) list.append(el('li', `${item.before} → ${item.after} · ${item.target}${item.count > 1 ? ` (${item.count} mentions)` : ''}`));
        preview.textContent = value.text;
      } catch (error) { if (active()) status.textContent = error.message; }
      finally { loading = false; if (active()) sync(); }
    });
    apply.addEventListener('click', () => {
      if (!active() || loading || !reviewed?.changes?.length) return;
      if (source !== text.value || sourceTitle !== title()) {
        status.textContent = 'Draft changed. Find wiki links again before applying.'; sync(); return;
      }
      previous = {before: source, after: reviewed.text};
      text.value = reviewed.text; changed(); reviewed = null;
      status.textContent = 'Links added to the draft. Save when ready, or undo link insertions.';
      list.replaceChildren(); preview.textContent = ''; sync(); text.focus();
    });
    undo.addEventListener('click', () => {
      if (!active() || !previous || text.value !== previous.after) return;
      text.value = previous.before; changed(); previous = null;
      status.textContent = 'Link insertions undone. Your original draft is restored.';
      sync(); text.focus();
    });
    sync();
    return panel;
  }

  return {templates, links};
}));
