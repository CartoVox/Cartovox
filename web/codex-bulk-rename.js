/* Every name in the world, on one sheet, editable in place.

   The Naming studio beside this one is a review queue: it surfaces the names
   that clash with each other or with something famous, forty at a time, and
   each decision is a modal. That is the right shape for "which of these is a
   problem" and the wrong shape for "I already have my own names for all of
   this" -- an author with a Compendium of their own had to find each entry and
   rename it one by one, which is what one of them asked us not to make them
   do.

   So this is the other shape: the whole registry as a table, filtered and
   searched, with the changed rows counted and sent in one act. It renders
   itself rather than going through the Compendium's markdown, because that
   pipeline sanitises inputs and buttons away -- imported lore is untrusted
   text and must stay inert. */
(function attachAtlasCodexBulkRename(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexBulkRename = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function codexBulkRenameModule() {
    'use strict';
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* The server takes at most 120 selections in one call, so a world with
       660 names is five calls rather than one refusal. */
    const BATCH_LIMIT = 120;
    /* More rows than this and the browser spends longer laying out the table
       than the author spends reading it; the filter is how you reach the rest. */
    const VISIBLE_LIMIT = 400;

    /* What each registry bucket is called in a sentence. */
    const TYPE_LABELS = Object.freeze({
      continents: 'Continents', oceans: 'Oceans', waters: 'Seas & straits',
      realms: 'Realms', cities: 'Cities & towns', rivers: 'Rivers',
      lakes: 'Lakes', ranges: 'Mountain ranges', deserts: 'Deserts',
      cultures: 'Cultures', powers: 'Places of power', peaks: 'Summits',
    });

    function label(type) {
      return TYPE_LABELS[type] || String(type || 'Other');
    }

    /* The two decisions the sheet makes, as plain functions of their inputs:
       which rows a filter and a search leave, and how a list of renames is
       cut into calls the route will accept. Kept out of the panel so they can
       be checked without standing a DOM up around them. */

    function nameOf(record) {
      return String(record?.canonical || record?.generated || '');
    }

    /** The rows a filter and a search leave, in registry order. */
    function visible(records, { type = 'all', query = '' } = {}) {
      const needle = String(query || '').trim().toLowerCase();
      return (records || []).filter(record => {
        if (type !== 'all' && record.type !== type) return false;
        if (!needle) return true;
        return `${nameOf(record)} ${record.type} ${record.feature_id} `
          .toLowerCase().includes(needle);
      });
    }

    /** How many of each kind there are, biggest first. */
    function tally(records) {
      const byType = new Map();
      for (const record of records || []) {
        byType.set(record.type, (byType.get(record.type) || 0) + 1);
      }
      return new Map([...byType.entries()].sort((a, b) => b[1] - a[1]));
    }

    /** A rename list cut into calls the route will take. */
    function batches(selections, limit = BATCH_LIMIT) {
      const rows = (selections || []).filter(
        row => row && String(row.selected || '').trim());
      const out = [];
      for (let at = 0; at < rows.length; at += limit) {
        out.push(rows.slice(at, at + limit));
      }
      return out;
    }

    /** What a record's name means as the registry reports it now. */
    function meaningOf(record) {
      return String(record?.gloss || '');
    }

    /** Whether typing `value` over `record` is a change worth sending. */
    function isEdit(record, value) {
      const text = String(value ?? '');
      return Boolean(text.trim()) && text !== nameOf(record);
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const request = context.fetch || ((...args) => fetch(...args));
      const announce = context.announceInteraction || (() => {});
      const listeners = [];
      /* Only what the author actually changed. A row they typed in and then
         typed back is not an edit, so the count never overstates the act. */
      let edits = new Map();
      /* A name's meaning, typed beside it (a tester: "how do you change the
         meaning of names in Rename everything?" -- it could not be). */
      let meanings = new Map();
      let suggestedMeanings = new Map();
      const drafts = state.nameBulkDrafts ||= new Map();
      let currentDraft = null;

      function selectDraft() {
        const world = state.activeWorldId;
        if (!drafts.has(world)) drafts.set(world, {world, edits: new Map(),
          meanings: new Map(), suggestions: new Map(), revision: state.activeWorldData?.names_revision});
        currentDraft = drafts.get(world);
        edits = currentDraft.edits;
        meanings = currentDraft.meanings;
        suggestedMeanings = currentDraft.suggestions;
        if (!edits.size && !meanings.size) currentDraft.revision = state.activeWorldData?.names_revision;
        return currentDraft;
      }
      let filterType = 'all';
      let query = '';
      let busy = false;
      let initialized = false;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push({ target, type, handler });
      }

      function host() {
        return context.host?.() || doc.getElementById?.('dossier-content') || null;
      }

      function records() {
        const registry = state.activeWorldData?.summary?.name_registry
          || state.activeWorldData?.name_registry || {};
        return Array.isArray(registry.records) ? registry.records : [];
      }

      /* A row is what the author would see it as: its own name, what it was
         called before they touched it, and what kind of thing it is. */
      function rows() {
        return visible(records(), { type: filterType, query });
      }

      function counts() {
        return tally(records());
      }

      function pendingFor(record) {
        return edits.has(record.id) ? edits.get(record.id) : nameOf(record);
      }

      function changedIds() {
        return new Set([...edits.keys(), ...meanings.keys()]);
      }

      /* A new name does not inherit the old one's meaning, so its box is
         emptied while the name is changed rather than suggesting it will. */
      function meaningBaseline(record) {
        return edits.has(record.id) ? '' : meaningOf(record);
      }

      function meaningShown(record) {
        return meanings.has(record.id) ? meanings.get(record.id) : meaningBaseline(record);
      }

      function meaningPlaceholder(record) {
        if (edits.has(record.id)) return t('A new name — say what it means');
        return record.meaning_source === 'unrecorded'
          ? t('Not recorded — say what it means') : t('What it means');
      }

      function rowHtml(record) {
        const current = nameOf(record);
        const value = pendingFor(record);
        const meaning = meaningShown(record);
        const changed = value !== current || meanings.has(record.id);
        return `<tr class="bulk-rename-row${changed ? ' is-changed' : ''}"
                    data-rename-row="${escapeHtml(record.id)}">
          <td class="bulk-rename-kind">${escapeHtml(t(label(record.type)))}</td>
          <td class="bulk-rename-input">
            <input type="text" value="${escapeHtml(value)}"
                   data-rename-entity="${escapeHtml(record.id)}"
                   aria-label="${escapeHtml(t('Name for {name}', { name: current }))}"
                   spellcheck="false">
            ${/^(cities|realms|tongues):/.test(record.id) ? `<button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="${escapeHtml(record.id)}">${escapeHtml(t('Edit all fields'))}</button>` : ''}
            ${context.suggestNames ? `<button type="button" class="btn btn-ghost btn-sm" data-rename-suggest="${escapeHtml(record.id)}" aria-label="${escapeHtml(t('Suggest names for {name}', { name: current }))}" data-i18n="Suggest names">Suggest names</button>` : ''}
          </td>
          <td class="bulk-rename-was">${changed
            ? escapeHtml(t('was {name}', { name: current })) : ''}</td>
          <td class="bulk-rename-gloss">
            <input type="text" value="${escapeHtml(meaning)}"
                   data-rename-meaning="${escapeHtml(record.id)}"
                   aria-label="${escapeHtml(t('What {name} means', { name: current }))}"
                   placeholder="${escapeHtml(meaningPlaceholder(record))}"
                   maxlength="200" spellcheck="true">
          </td>
        </tr>`;
      }

      function render() {
        selectDraft();
        const target = host();
        if (!target) return;
        const all = records();
        if (!all.length) {
          target.innerHTML = '<div class="empty-state"><p data-i18n="This world has no name registry yet.">This world has no name registry yet.</p></div>';
          return;
        }
        const shown = rows();
        const byType = counts();
        const options = ['all', ...byType.keys()];
        const changed = changedIds().size;
        target.innerHTML = `
          <div class="bulk-rename" data-bulk-rename>
            <h1 data-i18n="Rename everything">Rename everything</h1>
            <p class="bulk-rename-intro" data-hint data-i18n="Applied names are kept against their feature and survive regeneration.">Applied names are kept against their feature and survive regeneration.</p>
            <div class="bulk-rename-bar">
              <label class="bulk-rename-filter">
                <span data-i18n="Show">Show</span>
                <select data-rename-filter>${options.map(type => `
                  <option value="${escapeHtml(type)}"${type === filterType ? ' selected' : ''}>${
                    type === 'all'
                      ? escapeHtml(t('Everything ({count})', { count: all.length }))
                      : `${escapeHtml(t(label(type)))} (${byType.get(type)})`}</option>`).join('')}
                </select>
              </label>
              <label class="bulk-rename-search">
                <span data-i18n="Find">Find</span>
                <input type="search" data-rename-search value="${escapeHtml(query)}"
                       placeholder="a name, or part of one" spellcheck="false" data-i18n-attrs="placeholder">
              </label>
              <span class="bulk-rename-count" role="status" aria-live="polite">${escapeHtml(countText(changed))}</span>
              <button type="button" class="btn btn-ghost btn-sm" data-rename-revert
                      ${changed ? '' : 'disabled'} data-i18n="Undo all">Undo all</button>
              <button type="button" class="btn btn-primary btn-sm" data-rename-apply
                      ${changed && !busy ? '' : 'disabled'}>${escapeHtml(applyText(changed))}</button>
            </div>
            <table class="bulk-rename-table">
              <thead><tr><th data-i18n="Kind">Kind</th><th data-i18n="Name">Name</th><th></th><th data-i18n="Meaning">Meaning</th></tr></thead>
              <tbody>${shown.slice(0, VISIBLE_LIMIT).map(rowHtml).join('')}</tbody>
            </table>
            ${shown.length > VISIBLE_LIMIT ? `<p class="bulk-rename-overflow">${escapeHtml(t('Showing {shown} of {count}.', { shown: VISIBLE_LIMIT, count: shown.length }))}</p>` : ''}
            ${shown.length ? '' : '<p class="bulk-rename-overflow" data-i18n="Nothing matches that.">Nothing matches that.</p>'}
          </div>`;
      }

      /* Typing. The row is marked as it changes rather than on apply, so the
         author can see at a glance which ones they have touched. */
      function markRow(id, record) {
        const row = host()?.querySelector?.(`[data-rename-row="${id}"]`);
        row?.classList?.toggle('is-changed', edits.has(id) || meanings.has(id));
        const was = row?.querySelector?.('.bulk-rename-was');
        if (was) was.textContent = edits.has(id) ? t('was {name}', { name: nameOf(record) }) : '';
        const meaning = row?.querySelector?.('[data-rename-meaning]');
        if (meaning && !meanings.has(id)) {
          meaning.value = meaningBaseline(record);
          meaning.placeholder = meaningPlaceholder(record);
        }
      }

      function onInput(event) {
        selectDraft();
        const meaningInput = event.target?.closest?.('[data-rename-meaning]');
        if (meaningInput) {
          const id = meaningInput.dataset.renameMeaning;
          const record = records().find(row => row.id === id);
          if (!record) return;
          const value = String(meaningInput.value || '');
          if (value.trim() !== meaningBaseline(record).trim()) meanings.set(id, value);
          else meanings.delete(id);
          markRow(id, record);
          syncBar();
          return;
        }
        const input = event.target?.closest?.('[data-rename-entity]');
        if (input) {
          const id = input.dataset.renameEntity;
          const record = records().find(row => row.id === id);
          if (!record) return;
          const value = String(input.value || '');
          const suggested = suggestedMeanings.get(id);
          if (suggested && value !== suggested.name) {
            if (meanings.get(id) === suggested.meaning) meanings.delete(id);
            suggestedMeanings.delete(id);
          }
          if (isEdit(record, value)) edits.set(id, value);
          else edits.delete(id);
          markRow(id, record);
          syncBar();
          return;
        }
        const search = event.target?.closest?.('[data-rename-search]');
        if (search) { query = String(search.value || ''); render(); focusSearch(); }
      }

      function focusSearch() {
        const search = host()?.querySelector?.('[data-rename-search]');
        if (!search) return;
        search.focus();
        const end = search.value.length;
        search.setSelectionRange?.(end, end);
      }

      /* The bar's words: how many names are changed, and the apply button. */
      function countText(changed) {
        if (!changed) return t('No changes yet');
        return changed === 1 ? t('1 name changed') : t('{count} names changed', { count: changed });
      }

      function applyText(changed) {
        if (busy) return t('Applying…');
        if (!changed) return t('Apply changes');
        return changed === 1 ? t('Apply 1 change') : t('Apply {count} changes', { count: changed });
      }

      /* Only the bar, so a repaint never takes the cursor out of the box the
         author is typing in. */
      function syncBar() {
        const target = host();
        const count = target?.querySelector?.('.bulk-rename-count');
        const apply = target?.querySelector?.('[data-rename-apply]');
        const revert = target?.querySelector?.('[data-rename-revert]');
        const changed = changedIds().size;
        if (count) {
          count.textContent = countText(changed);
        }
        if (apply) {
          apply.disabled = !changed || busy;
          apply.textContent = applyText(changed);
        }
        if (revert) revert.disabled = !changed;
      }

      function onChange(event) {
        const filter = event.target?.closest?.('[data-rename-filter]');
        if (!filter) return;
        filterType = String(filter.value || 'all');
        render();
      }

      async function apply() {
        const source = selectDraft();
        if (busy || !changedIds().size || !state.activeWorldId) return false;
        const byId = new Map(records().map(record => [record.id, record]));
        const selections = Array.from(changedIds(), entity_id => {
          const record = byId.get(entity_id);
          const row = { entity_id,
            selected: String(edits.has(entity_id) ? edits.get(entity_id) : nameOf(record)).trim() };
          // A meaning left as it was is not sent, so a suggested name still
          // brings its own; an edited one is the author's, even if emptied.
          if (meanings.has(entity_id)) row.meaning = String(meanings.get(entity_id)).trim();
          return row;
        }).filter(row => row.selected);
        busy = true;
        syncBar();
        let done = 0;
        try {
          for (const slice of batches(selections)) {
            if (state.activeWorldId !== source.world) throw new Error(t('The active world changed. The remaining drafts are kept with their world.'));
            const response = await request(
              `/api/worlds/${encodeURIComponent(source.world)}/names/batch`, {
                method: 'PATCH', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ selections: slice, revision: source.revision }),
              });
            const result = await response.json();
            if (!response.ok) {
              if (response.status === 409 && state.activeWorldId === source.world) {
                await context.refreshWorldData?.({ redrawLabels: false });
                // Show the newer names alongside the retained inputs. Only a
                // new Apply click may send them against this reviewed version.
                source.revision = state.activeWorldData?.names_revision;
              }
              throw new Error(result.error || t('names were not saved'));
            }
            source.revision = result.revision;
            done += (result.applied || slice).length;
            // Clear as they land, so a failure halfway leaves the boxes that
            // did not save still filled in and still countable.
            for (const row of slice) {
              source.edits.delete(row.entity_id); source.meanings.delete(row.entity_id);
              source.suggestions.delete(row.entity_id);
            }
          }
          if (state.activeWorldId === source.world) await context.refreshWorldData?.();
          announce('completed', done === 1 ? t('1 name applied') : t('{count} names applied', { count: done }),
                   t('They survive regeneration.'));
        } catch (error) {
          announce('failed', t('Those names were not all saved'), error.message,
                   t('{done} of {count} were applied; the rest are still in the boxes.', { done, count: selections.length }));
        } finally {
          busy = false;
          render();
        }
        return true;
      }

      function revert() {
        selectDraft();
        if (!changedIds().size) return;
        edits.clear();
        meanings.clear();
        suggestedMeanings.clear();
        render();
      }

      function onClick(event) {
        selectDraft();
        const suggest = event.target?.closest?.('[data-rename-suggest]');
        if (suggest && !busy) {
          const id = suggest.dataset.renameSuggest;
          const world = state.activeWorldId;
          context.suggestNames?.(id, candidate => {
            if (state.activeWorldId !== world || busy) return;
            selectDraft();
            edits.set(id, candidate.name);
            meanings.set(id, candidate.meaning || '');
            suggestedMeanings.set(id, {name: candidate.name, meaning: candidate.meaning || ''});
            render();
            [...(host()?.querySelectorAll?.('[data-rename-entity]') || [])]
              .find(input => input.dataset.renameEntity === id)?.focus?.();
          });
          return;
        }
        if (event.target?.closest?.('[data-rename-apply]')) { apply(); return; }
        if (event.target?.closest?.('[data-rename-revert]')) revert();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        const target = host();
        listen(target, 'input', onInput);
        listen(target, 'change', onChange);
        listen(target, 'click', onClick);
        return controller;
      }

      function dispose() {
        for (const entry of listeners.splice(0)) {
          entry.target.removeEventListener?.(entry.type, entry.handler);
        }
        edits.clear();
        meanings.clear();
        drafts.clear();
        currentDraft = null;
        initialized = false;
      }

      const controller = Object.freeze({
        init, dispose, render, apply, revert,
        pendingCount: () => changedIds().size,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, visible, tally, batches, isEdit, meaningOf,
             nameOf, label, BATCH_LIMIT, VISIBLE_LIMIT, TYPE_LABELS };
  }));
