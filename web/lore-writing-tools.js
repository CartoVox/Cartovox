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
    const panel = el('details', null, {class: 'lore-writing-tools'});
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

  return {templates};
}));
