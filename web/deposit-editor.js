/*
 * CartoVox deposit editor.
 *
 * A tester asked "Is it possible to manually add resources or change them?".
 * The deposits layer (deposits-layer.js) shows the deposits the world's rock
 * places; this module lets the author change one from its card (another
 * kind, a name, grade, size, status, hidden from the players, notes), move
 * it to a spot clicked on the map, remove it (listed under Removed, to
 * restore) or add one of their own, of a listed kind or a kind of their own.
 * Every change is saved at once (POST /api/worlds/<id>/deposits,
 * world/deposit_edits.py) naming the revision it read; the answer carries
 * the deposits read again and the step that undoes it.
 */
(function attachAtlasDepositEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDepositEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function depositEditorModule() {
  'use strict';

  const NEW_KIND = '__new';
  const SHAPE_LABELS = Object.freeze({
    round: 'Round', cut: 'Cut stone', triangle: 'Triangle', drop: 'Drop', square: 'Square', star: 'Star',
  });
  /* Grade and size in sentence case, as Status beside them reads; the saved
     values stay the lowercase words (world/deposit_edits.py). */
  const GRADE_LABELS = Object.freeze({
    poor: 'Poor', workable: 'Workable', rich: 'Rich', legendary: 'Legendary',
  });
  const SIZE_LABELS = Object.freeze({
    small: 'Small', medium: 'Medium', large: 'Large', vast: 'Vast',
  });
  /* The two pin shapes no group has; the four group shapes are the layer's. */
  const EXTRA_SHAPES = Object.freeze({
    square: 'M-4.6-4.6H4.6V4.6H-4.6Z',
    star: 'M0-6.2 1.7-1.9 6.1-1.9 2.6 0.8 3.9 5.2 0 2.6-3.9 5.2-2.6 0.8-6.1-1.9-1.7-1.9Z',
  });
  const GROUP_OF_SHAPE = Object.freeze({ round: 'metals', cut: 'gems', triangle: 'other', drop: 'fuels' });

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const data = () => context.data?.() || null;
    const node = id => doc.getElementById?.(id) || null;
    const undo = [];
    let busy = false;
    let placing = null;
    let message = '';

    const edits = () => data()?.edits || { revision: 0, kinds: [], removed: [], unmatched: [] };

    function say(text) {
      message = text || '';
      const line = node('deposits-edit-status');
      if (line) line.textContent = message;
      // And beside Save, where a refusal is seen: the panel's line can sit
      // below the form, out of sight.
      const formLine = node('deposit-card')?.querySelector?.('[data-deposit-form-status]');
      if (formLine) formLine.textContent = message;
    }

    async function send(body, done) {
      if (busy || !state.activeWorldId) return null;
      busy = true;
      renderPanel();
      const worldId = state.activeWorldId;
      say(t('Saving the deposit…'));
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/deposits`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ revision: edits().revision, ...body }),
        });
        const answer = await response.json();
        if (state.activeWorldId !== worldId) return null;
        if (response.status === 409) {
          // Changed in another window: read again, and say so.
          await context.reload?.();
          say(answer.error || t('The deposits were changed in another window.'));
          return null;
        }
        if (!response.ok) throw new Error(answer.error || t('Could not save the deposit'));
        context.saved?.(answer);
        if (answer.undo && !body.undoing) undo.push(answer.undo);
        say(answer.incomplete?.length ? answer.incomplete.join(' ') : done);
        context.announce?.('completed', message);
        return answer;
      } catch (error) {
        say(t('Could not save the deposit: {error}', { error: error.message }));
        return null;
      } finally {
        busy = false;
        renderPanel();
      }
    }

    function target(row) {
      return { id: row.id, mineral: row.mineral, lat: Number(row.lat), lon: Number(row.lon) };
    }

    /* What names the deposit to the server: its saved edit, or the deposit itself. */
    function naming(row) {
      return row.edit_id ? { id: row.edit_id } : { target: target(row) };
    }

    function kindOptions(selected, allowNew = true) {
      const minerals = data()?.minerals || [];
      const groups = data()?.groups || [];
      return groups.map(group => {
        const rows = minerals.filter(row => row.group === group.id);
        return rows.length ? `<optgroup label="${escapeHtml(t(group.label))}">${rows.map(row =>
          `<option value="${escapeHtml(row.id)}"${row.id === selected ? ' selected' : ''}>${escapeHtml(kindName(row))}</option>`).join('')}</optgroup>` : '';
      }).join('') + (allowNew ? `<option value="${NEW_KIND}">${escapeHtml(t('A kind of my own'))}</option>` : '');
    }

    const kindName = row => row.custom || row.authored_name ? row.name : t(row.name);

    function choice(name, label, values, selected, blank) {
      return `<label class="deposit-edit-field"><span>${escapeHtml(t(label))}</span>
        <select name="${name}">${blank ? `<option value="">${escapeHtml(t(blank))}</option>` : ''}${values.map(([value, text]) =>
          `<option value="${escapeHtml(value)}"${value === selected ? ' selected' : ''}>${escapeHtml(text)}</option>`).join('')}</select></label>`;
    }

    function showBatchForm(card, title, fields, submitBatch) {
      card.innerHTML = `<form class="deposit-edit-form" data-deposit-batch-form>
        <strong>${escapeHtml(title)}</strong>${fields}
        <p class="side-note" data-deposit-form-status role="status" aria-live="polite"></p>
        <div class="deposit-card-actions">
          <button type="submit" class="btn btn-primary btn-sm">${escapeHtml(t('Save'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-deposit-edit="cancel">${escapeHtml(t('Cancel'))}</button>
        </div></form>`;
      card.classList.remove('hidden');
      const formNode = card.querySelector('[data-deposit-batch-form]');
      formNode.addEventListener('submit', async event => {
        event.preventDefault();
        const save = formNode.querySelector('[type="submit"]');
        save.disabled = true;
        if (await submitBatch(new FormData(formNode))) context.closeCard?.();
        save.disabled = false;
      });
      formNode.querySelector('select')?.focus();
      return formNode;
    }

    function renameKindForm() {
      const card = node('deposit-card');
      const minerals = data()?.minerals || [];
      if (!card || !minerals.length) return;
      const revision = edits().revision;
      const kind = `<label class="deposit-edit-field"><span>${escapeHtml(t('Kind'))}</span>
        <select name="mineral">${kindOptions('', false)}</select></label>`;
      const formNode = showBatchForm(card, t('Rename deposit kind'), `${kind}
        <label class="deposit-edit-field"><span>${escapeHtml(t('New name'))}</span>
          <input name="name" maxlength="40" aria-describedby="deposit-rename-help"></label>
        <p class="side-note" id="deposit-rename-help">${escapeHtml(t('Applies across this world. Clear the name to restore the original.'))}</p>`,
      values => send({ action: 'rename_kind', id: values.get('mineral'), name: values.get('name'), revision },
        t('Deposit kind name saved.')));
      const select = formNode.elements.mineral;
      const update = () => {
        const row = minerals.find(item => item.id === select.value);
        formNode.elements.name.value = row?.authored_name ? row.name : '';
        formNode.elements.name.placeholder = row ? kindName(row) : '';
      };
      select.addEventListener('change', update);
      update();
    }

    function bulkForm() {
      const card = node('deposit-card');
      const ids = (context.shown?.() || []).map(row => row.id);
      if (!card || !ids.length) return;
      const revision = edits().revision;
      const keep = t('Keep current');
      const reset = ['__default', t('As placed')];
      const grades = Object.entries(GRADE_LABELS).map(([value, label]) => [value, t(label)]);
      const sizes = Object.entries(SIZE_LABELS).map(([value, label]) => [value, t(label)]);
      showBatchForm(card, t('Bulk edit deposits'), `
        <p class="side-note">${escapeHtml(t('Changes apply to the {count} deposits currently shown.', { count: ids.length }))}</p>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Kind'))}</span><select name="mineral">
          <option value="">${escapeHtml(keep)}</option>${kindOptions('', false)}</select></label>
        ${choice('grade', 'Grade', [...grades, reset], '', 'Keep current')}
        ${choice('size', 'Size', [...sizes, reset], '', 'Keep current')}
        ${choice('status', 'Status', [['worked', t('Worked')], ['known', t('Known, not worked')],
          ['__default', t('As the world decides')]], '', 'Keep current')}
        ${choice('secret', 'Visibility', [['hide', t('Hidden from players')], ['show', t('Visible to players')]], '', 'Keep current')}
        <label class="deposit-edit-field"><span>${escapeHtml(t('Notes'))}</span>
          <textarea name="notes" rows="3" maxlength="2000" placeholder="${escapeHtml(keep)}"></textarea></label>`,
      values => {
        const changes = Object.fromEntries([...values].filter(([, value]) => value.trim()).map(([key, value]) =>
          [key, key === 'secret' ? value === 'hide' : value === '__default' && key !== 'notes' ? null : value]));
        if (Object.keys(changes).length) return send({ action: 'bulk_edit', ids, changes, revision }, t('Deposits updated.'));
        say(t('Say what to change'));
        return null;
      });
    }

    /* The form, in the deposit's card: ``row`` to change, or a new deposit at ``point``. */
    function form(row, point) {
      const card = node('deposit-card');
      if (!card) return;
      const own = row?.author_edit || {};
      const lists = edits();
      // Under the shelf sea only oil and gas lie (world/deposit_edits.py).
      const shelf = !row && point?.ground === 'shelf';
      const offshore = (data()?.minerals || []).find(item => item.offshore)?.id;
      const grades = (lists.grades || Object.keys(GRADE_LABELS)).map(value => [value, t(GRADE_LABELS[value] || value)]);
      const sizes = (lists.sizes || Object.keys(SIZE_LABELS)).map(value => [value, t(SIZE_LABELS[value] || value)]);
      // The listed goods, then the author's own ("Your goods" below).
      const goods = (lists.market_goods || []).map(good => [good.id, good.own ? t('{good} (yours)', { good: good.label }) : good.label]);
      const groups = (data()?.groups || []).map(group => [group.id, t(group.label)]);
      const shapes = (lists.shapes || Object.keys(SHAPE_LABELS)).map(value => [value, t(SHAPE_LABELS[value] || value)]);
      card.innerHTML = `<form class="deposit-edit-form" data-deposit-form>
        <div class="deposit-card-head"><div><span class="eyebrow">${escapeHtml(row ? row.mineral_name : t('New deposit'))}</span>
          <strong>${escapeHtml(row ? t('Edit deposit') : t('Add a deposit'))}</strong></div>
          <button type="button" class="icon-btn" data-deposit-edit="cancel" data-panel-close aria-label="Close deposit editor" data-i18n-attrs="aria-label">×</button></div>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Kind'))}</span>
          <select name="mineral" required>${kindOptions(row ? row.mineral : (own.mineral || (shelf && offshore) || 'silver'))}</select></label>
        ${shelf ? `<p class="side-note">${escapeHtml(t('This spot is under the shallow shelf sea, where only oil and gas lie; every other kind lies on land.'))}</p>` : ''}
        <fieldset class="deposit-edit-kind hidden" data-deposit-new-kind>
          <legend>${escapeHtml(t('A kind of my own'))}</legend>
          <label class="deposit-edit-field"><span>${escapeHtml(t('Name of the kind'))}</span>
            <input name="kind_name" maxlength="40" placeholder="${escapeHtml(t('dragonglass, spice, horses…'))}"></label>
          ${choice('kind_group', 'Group', groups, 'other')}
          ${choice('kind_shape', 'Pin shape', shapes, 'star')}
          ${choice('kind_good', 'Sells in markets as', goods, '', 'Not sold in markets')}
        </fieldset>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Name'))}</span>
          <input name="name" maxlength="80" value="${escapeHtml(own.name || '')}" placeholder="${escapeHtml(row?.name || t('As the world names it'))}"></label>
        ${choice('grade', 'Grade', grades, own.grade || (row ? '' : 'workable'), row ? 'As placed' : '')}
        ${choice('size', 'Size', sizes, own.size || (row ? '' : 'medium'), row ? 'As placed' : '')}
        ${choice('status', 'Status', [['worked', t('Worked')], ['known', t('Known, not worked')]], own.status || (row ? '' : 'worked'), 'As the world decides')}
        <label class="deposit-edit-check"><input type="checkbox" name="secret"${own.secret ? ' checked' : ''}> <span>${escapeHtml(t('Hidden from players'))}</span></label>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Notes'))}</span>
          <textarea name="notes" rows="3" maxlength="2000">${escapeHtml(own.notes || '')}</textarea></label>
        <p class="side-note" data-deposit-form-status role="status" aria-live="polite"></p>
        <div class="deposit-card-actions">
          <button type="submit" class="btn btn-primary btn-sm">${escapeHtml(t('Save'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-deposit-edit="cancel">${escapeHtml(t('Cancel'))}</button>
        </div>
      </form>`;
      card.classList.remove('hidden');
      const formNode = card.querySelector('[data-deposit-form]');
      formNode.dataset.row = row ? row.id : '';
      formNode.dataset.lat = point ? String(point.lat) : '';
      formNode.dataset.lon = point ? String(point.lon) : '';
      const kind = formNode.querySelector('select[name="mineral"]');
      kind.addEventListener('change', () => {
        formNode.querySelector('[data-deposit-new-kind]').classList.toggle('hidden', kind.value !== NEW_KIND);
      });
      formNode.addEventListener('submit', event => {
        event.preventDefault();
        void submit(formNode);
      });
      kind.focus?.();
    }

    /* The form for a market good of the author's own, in the deposit card:
       ``good`` to change, or a new one. */
    function goodForm(good) {
      const card = node('deposit-card');
      if (!card) return;
      const lists = edits();
      const groups = (lists.market_groups || []).map(row => [row.id, t(row.label)]);
      const kinds = (data()?.minerals || []).map(row => [row.id, row.custom ? row.name : t(row.name)]);
      const species = (lists.species || []).map(row => [row.id,
        row.group === 'author_species' ? row.name : t(row.name)]);
      const chosen = (values, held) => values.map(([value, text]) =>
        `<option value="${escapeHtml(value)}"${(held || []).includes(value) ? ' selected' : ''}>${escapeHtml(text)}</option>`).join('');
      card.innerHTML = `<form class="deposit-edit-form" data-deposit-good-form>
        <div class="deposit-card-head"><div><span class="eyebrow">${escapeHtml(t('Market good'))}</span>
          <strong>${escapeHtml(good ? t('Edit your good') : t('A good of your own'))}</strong></div>
          <button type="button" class="icon-btn" data-deposit-edit="cancel" data-panel-close aria-label="Close good editor" data-i18n-attrs="aria-label">×</button></div>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Name of the good'))}</span>
          <input name="good_name" maxlength="40" required value="${escapeHtml(good?.name || '')}" placeholder="${escapeHtml(t('dragonglass blades, moon-salt…'))}"></label>
        ${choice('good_group', 'Market group', groups, good?.group || 'luxuries')}
        <label class="deposit-edit-field"><span>${escapeHtml(t('Sold by the'))}</span>
          <input name="good_unit" maxlength="30" value="${escapeHtml(good?.unit || '')}" placeholder="${escapeHtml(t('flask, bolt, head… (blank: the cartload)'))}"></label>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Price where it is made (grain = 1)'))}</span>
          <input name="good_price" type="number" min="0.1" max="100" step="0.001" required value="${escapeHtml(String(good?.price ?? 5))}"></label>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Worked deposits of these kinds yield it'))}</span>
          <select name="good_deposits" multiple size="5">${chosen(kinds, good?.deposits)}</select></label>
        <label class="deposit-edit-field"><span>${escapeHtml(t('Towns near these species yield it'))}</span>
          <select name="good_species" multiple size="5">${chosen(species, good?.species)}</select></label>
        <p class="side-note">${escapeHtml(t('Ctrl-click (Cmd-click on a Mac) to choose several in a list.'))}</p>
        <p class="side-note">${escapeHtml(t('Markets carry it wherever a town works such a deposit or lives near such a species, and price it along their routes like any other good.'))}</p>
        <div class="deposit-card-actions">
          <button type="submit" class="btn btn-primary btn-sm">${escapeHtml(t('Save'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-deposit-edit="cancel">${escapeHtml(t('Cancel'))}</button>
        </div>
      </form>`;
      card.classList.remove('hidden');
      const formNode = card.querySelector('[data-deposit-good-form]');
      formNode.addEventListener('submit', event => {
        event.preventDefault();
        const values = new FormData(formNode);
        const name = String(values.get('good_name') || '').trim();
        if (!name) { say(t('Give the good a name')); return; }
        const deposits = values.getAll('good_deposits').map(String);
        const yielders = values.getAll('good_species').map(String);
        /* A good nothing yields sells nowhere: saying only "saved" left a
           newcomer looking for it in the markets (fresh-eyes walk, Delta V16). */
        const done = deposits.length || yielders.length
          ? t('{name} is one of your market goods now.', { name })
          : t('{name} is saved, but no market sells it until a deposit kind or a species yields it.', { name });
        void send({ action: 'good', good: {
          ...(good ? { id: good.id } : {}), name, group: values.get('good_group'),
          unit: String(values.get('good_unit') || '').trim(), price: Number(values.get('good_price')),
          deposits, species: yielders,
        } }, done).then(answer => { if (answer) context.closeCard?.(); });
      });
      formNode.querySelector('input[name="good_name"]')?.focus?.();
    }

    async function submit(formNode) {
      const values = new FormData(formNode);
      const row = (data()?.deposits || []).find(item => item.id === formNode.dataset.row) || null;
      let mineral = String(values.get('mineral') || '');
      if (mineral === NEW_KIND) {
        const name = String(values.get('kind_name') || '').trim();
        if (!name) { say(t('Give the kind a name')); return; }
        const made = await send({ action: 'kind', kind: {
          name, group: values.get('kind_group'), shape: values.get('kind_shape'), good: values.get('kind_good') || null,
        } }, t('{name} is a deposit kind of your own now.', { name }));
        if (!made) return;
        mineral = made.id;
      }
      const fields = {
        mineral, name: String(values.get('name') || '').trim(), grade: values.get('grade') || '',
        size: values.get('size') || '', status: values.get('status') || '', secret: values.get('secret') === 'on',
        notes: String(values.get('notes') || '').trim(),
      };
      let answer;
      if (row) {
        // The kind the rock placed is no change at all.
        if (mineral === (row.mineral) && !row.author_edit?.mineral) fields.mineral = '';
        answer = await send({ action: 'edit', ...naming(row), changes: fields }, t('Deposit saved.'));
      } else {
        answer = await send({ action: 'add', deposit: { ...fields,
          lat: Number(formNode.dataset.lat), lon: Number(formNode.dataset.lon) } }, t('Deposit added.'));
      }
      if (answer) context.open?.(answer.id);
    }

    function setPlacing(next) {
      placing = next;
      context.placingChanged?.(Boolean(placing));
      context.hint?.(placing ? (placing.row
        ? t('Click the map where the deposit moves to · Escape cancels')
        : t('Click the map where the deposit goes · Escape cancels')) : null);
      renderPanel();
    }

    /* A click on a map while placing: the moved deposit's new spot, or a new one's. */
    async function placeAt(lat, lon) {
      const held = placing;
      if (!held) return false;
      setPlacing(null);
      if (held.row) {
        const answer = await send({ action: 'move', ...naming(held.row), changes: { lat, lon } }, t('Deposit moved.'));
        if (answer) context.open?.(answer.id);
      } else {
        /* No kind lies in the open ocean: refused at the click, as Move is,
           not after the form was filled in (fresh-eyes walk, Delta V16).
           The pick stays armed for a spot nearer the coast. */
        const ground = await groundAt(lat, lon);
        if (ground === 'ocean') {
          setPlacing(held);
          say(t('Oil and gas lie on land or under the shallow shelf sea, not the open ocean. Choose a spot nearer the coast.'));
          return true;
        }
        form(null, { lat, lon, ground });
      }
      return true;
    }

    /* The ground at a point (land, shelf or ocean); null when it cannot be
       read, and the save still holds the rule. */
    async function groundAt(lat, lon) {
      if (!state.activeWorldId) return null;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/deposits?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}&radius_km=1`);
        if (!response.ok) return null;
        return (await response.json()).ground || null;
      } catch (_error) {
        return null;
      }
    }

    function act(action, row) {
      if (action === 'edit' && row) form(row);
      else if (action === 'move' && row) setPlacing({ row });
      else if (action === 'remove' && row) {
        void send({ action: 'remove', ...naming(row) }, t('Deposit removed. Restore it from Removed below.'))
          .then(answer => { if (answer) context.closeCard?.(); });
      } else if (action === 'add') setPlacing({ row: null });
      else if (action === 'cancel') {
        setPlacing(null);
        context.closeCard?.();
      }
    }

    async function addAt(lat, lon) {
      const ground = await groundAt(Number(lat), Number(lon));
      if (ground === 'ocean') {
        say(t('Oil and gas lie on land or under the shallow shelf sea, not the open ocean. Choose a spot nearer the coast.'));
        return;
      }
      form(null, { lat: Number(lat), lon: Number(lon), ground });
    }

    async function undoLast() {
      const step = undo.pop();
      if (!step) { say(t('Nothing to undo.')); return; }
      const answer = await send({ ...step, undoing: true }, t('Undone.'));
      if (!answer) undo.push(step);
    }

    /* The card's own lines for an edited deposit, and its editing buttons. */
    function cardChips(row) {
      return `${row.edited && row.origin !== 'author' ? `<span class="deposit-chip">${escapeHtml(t('Edited'))}</span>` : ''}${row.origin === 'author' ? `<span class="deposit-chip">${escapeHtml(t('Author placed'))}</span>` : ''}${row.secret ? `<span class="deposit-chip">${escapeHtml(t('Hidden from players'))}</span>` : ''}`;
    }

    function cardNotes(row) {
      return row.notes ? `<p class="deposit-card-notes">${escapeHtml(row.notes)}</p>` : '';
    }

    function cardActions() {
      return `<button type="button" class="btn btn-ghost btn-sm" data-deposit-action="edit">${escapeHtml(t('Edit'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-deposit-action="move">${escapeHtml(t('Move'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-deposit-action="remove">${escapeHtml(t('Remove'))}</button>`;
    }

    function renderPanel() {
      const box = node('deposits-editing');
      if (!box) return;
      const lists = edits();
      const removed = lists.removed || [];
      const unmatched = lists.unmatched || [];
      const goods = lists.goods || [];
      const changed = lists.mineral_changed || [];
      const groupLabel = id => t((lists.market_groups || []).find(row => row.id === id)?.label || id);
      box.innerHTML = `<div class="deposit-edit-bar">
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Choose a point on the map for a deposit of your own." data-deposit-edit="add"${busy ? ' disabled' : ''}
            aria-pressed="${placing && !placing.row ? 'true' : 'false'}">${escapeHtml(t('Add a deposit'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-deposit-edit="undo"${busy || !undo.length ? ' disabled' : ''}>${escapeHtml(t('Undo'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Choose a new name for a mineral type in this world." data-deposit-edit="rename-kind"${busy || !data() ? ' disabled' : ''}>${escapeHtml(t('Rename deposit kind'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Review changes to the deposits matched by the current filters." data-deposit-edit="bulk"${busy || !context.shown?.().length ? ' disabled' : ''}>${escapeHtml(t('Bulk edit deposits'))}</button>
        </div>
        <p id="deposits-edit-status" class="side-note" role="status" aria-live="polite">${escapeHtml(message)}</p>
        ${lists.unreadable ? `<p class="side-note deposit-edit-unreadable" data-deposits-unreadable>${escapeHtml(t('Your deposit edits could not be read, so the deposits stand as the rock placed them. Mend deposit_edits.json or restore it from a revision; until then no deposit edit is saved.'))}</p>` : ''}
        <details class="deposit-edit-list" data-deposits-goods${goods.length ? ' open' : ''}><summary>${escapeHtml(t('Your market goods ({count})', { count: goods.length }))}</summary>
          <p class="side-note">${escapeHtml(t('Goods of your own that worked deposits or species yield, carried and priced by the markets.'))}</p><ul>
          ${goods.map(row => `<li><span>${escapeHtml(row.name)}<small>${escapeHtml(groupLabel(row.group))}${row.unit ? ` · ${escapeHtml(t('per {unit}', { unit: row.unit }))}` : ''}</small></span>
            <button type="button" class="btn btn-ghost btn-sm" data-deposit-good-edit="${escapeHtml(row.id)}"${busy ? ' disabled' : ''}>${escapeHtml(t('Edit'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-deposit-good-drop="${escapeHtml(row.id)}"${busy ? ' disabled' : ''}>${escapeHtml(t('Remove'))}</button></li>`).join('')}
          </ul>
          <button type="button" class="btn btn-ghost btn-sm" data-deposit-edit="good"${busy ? ' disabled' : ''}>${escapeHtml(t('Add a good of your own'))}</button>
        </details>
        ${removed.length ? `<details class="deposit-edit-list" data-deposits-removed><summary>${escapeHtml(t('Removed ({count})', { count: removed.length }))}</summary><ul>
          ${removed.map(row => `<li><span>${escapeHtml(row.label)}<small>${escapeHtml(row.mineral_name)}</small></span>
            <button type="button" class="btn btn-ghost btn-sm" data-deposit-restore="${escapeHtml(row.edit_id)}"${busy ? ' disabled' : ''}>${escapeHtml(t('Restore'))}</button></li>`).join('')}
        </ul></details>` : ''}
        ${unmatched.length ? `<details class="deposit-edit-list" open data-deposits-unmatched><summary>${escapeHtml(t('Edits that lost their deposit ({count})', { count: unmatched.length }))}</summary>
          <p class="side-note">${escapeHtml(t('A rebuild moved the rock under these edits. Keep each as a deposit of your own where it was, or let it go.'))}</p><ul>
          ${unmatched.map(row => `<li><span>${escapeHtml(row.name || row.mineral_name)}<small>${escapeHtml(row.reason === 'water'
            ? t('{kind}: now under water', { kind: row.mineral_name }) : t('{kind}: no longer found', { kind: row.mineral_name }))}</small></span>
            ${row.reason === 'gone' ? `<button type="button" class="btn btn-ghost btn-sm" data-deposit-adopt="${escapeHtml(row.edit_id)}"${busy ? ' disabled' : ''}>${escapeHtml(t('Keep as my own'))}</button>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-deposit-forget="${escapeHtml(row.edit_id)}"${busy ? ' disabled' : ''}>${escapeHtml(t('Let it go'))}</button></li>`).join('')}
        </ul></details>` : ''}
        ${changed.length ? `<details class="deposit-edit-list" open data-deposits-changed><summary>${escapeHtml(t('Edits whose deposit changed kind ({count})', { count: changed.length }))}</summary>
          <p class="side-note">${escapeHtml(t('A rebuild put another mineral where these deposits lay. Your edits kept to the place.'))}</p><ul>
          ${changed.map(row => `<li><span>${escapeHtml(row.name || row.to_name)}<small>${escapeHtml(t('{was} is now {now}', { was: row.from_name, now: row.to_name }))}</small></span>
            <button type="button" class="btn btn-ghost btn-sm" data-deposit-follow="${escapeHtml(row.edit_id)}"${busy ? ' disabled' : ''}>${escapeHtml(t('Keep it as {kind}', { kind: row.to_name }))}</button></li>`).join('')}
        </ul></details>` : ''}`;
    }

    function onPanelClick(event) {
      const button = event.target.closest?.('button');
      if (!button) return;
      if (button.dataset.depositEdit === 'add') act(placing && !placing.row ? 'cancel' : 'add');
      else if (button.dataset.depositEdit === 'undo') void undoLast();
      else if (button.dataset.depositEdit === 'rename-kind') renameKindForm();
      else if (button.dataset.depositEdit === 'bulk') bulkForm();
      else if (button.dataset.depositEdit === 'good') goodForm(null);
      else if (button.dataset.depositGoodEdit) {
        goodForm((edits().goods || []).find(row => row.id === button.dataset.depositGoodEdit) || null);
      } else if (button.dataset.depositGoodDrop) {
        void send({ action: 'good', id: button.dataset.depositGoodDrop, good: null }, t('Good removed.'));
      }
      else if (button.dataset.depositRestore) {
        const id = button.dataset.depositRestore;
        void send({ action: 'restore', id }, t('Deposit restored.')).then(answer => {
          if (answer) context.open?.(answer.id);
        });
      } else if (button.dataset.depositAdopt) {
        void send({ action: 'adopt', id: button.dataset.depositAdopt }, t('Kept as a deposit of your own.'));
      } else if (button.dataset.depositFollow) {
        // The deposit as the rebuilt rock placed it (before any move of the author's).
        const row = (edits().mineral_changed || []).find(item => item.edit_id === button.dataset.depositFollow);
        if (row) {
          void send({ action: 'follow', id: row.edit_id, target: {
            id: row.deposit_id, mineral: row.to, lat: Number(row.lat), lon: Number(row.lon) } },
          t('The edit now names the deposit as it is.'));
        }
      } else if (button.dataset.depositForget) {
        void send({ action: 'put', id: button.dataset.depositForget, record: null }, t('Edit let go.'));
      }
    }

    /* The card's form as it opened: each one focuses a field of its own. */
    let held = null, began = '';
    const read = form => JSON.stringify([...new FormData(form)]);
    const openForm = () => node('deposit-card')?.querySelector?.('form') || null;
    function onCardFocus() {
      const form = openForm();
      if (form && form !== held) { held = form; began = read(form); }
    }
    const changed = () => Boolean(held?.checkVisibility?.()) && held === openForm() && read(held) !== began;
    const mayLeave = async () => !globalThis.CartoVoxClose || globalThis.CartoVoxClose.discard(changed);

    /* Out of the form to where it was opened from; the panel stays. */
    function leaveForm() {
      const row = held?.dataset?.row;
      act('cancel');
      const pin = row && [...doc.querySelectorAll('[data-deposit-id]')].find(item => item.dataset.depositId === row);
      (pin || node('deposits-editing')?.querySelector?.('[data-deposit-edit="add"]'))?.focus?.({ preventScroll: true });
    }

    async function onCardClick(event) {
      const button = event.target.closest?.('[data-deposit-edit="cancel"]');
      // Cancel says that it discards; the corner's × asks.
      if (button && (!button.hasAttribute?.('data-panel-close') || await mayLeave())) leaveForm();
    }

    async function onCardKey(event) {
      if (event.key !== 'Escape' || event.defaultPrevented || !openForm()) return;
      event.preventDefault();
      event.stopPropagation();
      if (await mayLeave()) leaveForm();
    }

    function onKey(event) {
      if (event.key === 'Escape' && placing) {
        event.preventDefault();
        setPlacing(null);
      }
    }

    function init() {
      node('deposits-editing')?.addEventListener('click', onPanelClick);
      node('deposit-card')?.addEventListener('click', onCardClick);
      node('deposit-card')?.addEventListener('focusin', onCardFocus);
      node('deposit-card')?.addEventListener('keydown', onCardKey);
      doc.addEventListener?.('keydown', onKey);
      renderPanel();
    }

    function reset() {
      undo.length = 0;
      placing = null;
      message = '';
      renderPanel();
    }

    function dispose() {
      node('deposits-editing')?.removeEventListener('click', onPanelClick);
      node('deposit-card')?.removeEventListener('click', onCardClick);
      node('deposit-card')?.removeEventListener('focusin', onCardFocus);
      node('deposit-card')?.removeEventListener('keydown', onCardKey);
      doc.removeEventListener?.('keydown', onKey);
    }

    return {
      init, dispose, reset, renderPanel, act, addAt, placeAt, undoLast, cardChips, cardNotes, cardActions,
      isPlacing: () => Boolean(placing),
      mayLeave,
      isMoving: () => Boolean(placing?.row),
    };
  }

  /* A pin's shape for an author's kind; null for the group shapes. */
  function shapePath(shape) {
    return EXTRA_SHAPES[shape] || null;
  }

  return { create, shapePath, GROUP_OF_SHAPE, SHAPE_LABELS };
}));
