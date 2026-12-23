/* Name a place by what it should mean (world/name_by_meaning.py). The
   author says it in plain words; the place's own tongue offers names built
   from its roots for those words, each saying which root carries which
   word and where only the nearest root would do. Choosing one is the
   ordinary locked name choice, with its meaning. */
(function attachAtlasNameByMeaning(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNameByMeaning = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function nameByMeaningModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const KIND_WORDS = {city: 'town', realm: 'realm', river: 'river', lake: 'lake', range: 'mountain range',
    desert: 'desert', continent: 'continent', sea: 'sea', forest: 'forest', bay: 'bay', gulf: 'gulf'};

  /* "Varg ‘wolf’ for wolf · Hav ‘the open sea’, the nearest to harbour". */
  function rootsLine(candidate, draft = false) {
    return (candidate?.roots || []).map(part => {
      const said = `${part.form} ‘${part.meaning}’`;
      if (!part.match) return said;
      if (part.match === 'added') return draft ? `${said}, an extra root` : `${said}, for the kind of place`;
      if (part.match === 'near') return `${said}, the nearest to “${part.word}”`;
      return `${said} for “${part.word}”`;
    }).join(' · ');
  }

  /* What the tongue could not say as asked, in a sentence each. */
  function notes(result) {
    if (!result) return [];
    const out = [];
    const near = (result.read || []).filter(row => row.match === 'near').map(row => `“${row.word}”`);
    if (near.length) out.push(`${result.tongue} has no root that means ${near.join(' or ')}; the nearest in sense are used, and say so.`);
    if ((result.unread || []).length) {
      out.push(`${result.tongue} has nothing for ${result.unread.map(word => `“${word}”`).join(' or ')}, so ${result.unread.length === 1 ? 'it is' : 'they are'} left out.`);
    }
    if ((result.dropped || []).length) {
      out.push(`A name carries three words at most: ${result.dropped.map(word => `“${word}”`).join(', ')} left out.`);
    }
    return out;
  }

  function create(context) {
    const {document: doc, state, escapeHtml, choose} = context;
    const request = context.fetch;
    let open = null, result = null, asked = '', status = '', busy = false;
    let session = 0, shuffle = 0, selection = null, afterClose = null, returnFocus = null, underlay = null;
    const modal = () => doc.getElementById('name-meaning-modal');

    function record(entityId) {
      const registry = state.activeWorldData?.summary?.name_registry || state.activeWorldData?.name_registry || {};
      const found = (registry.records || []).find(row => row.id === entityId);
      if (found) {
        const names = state.activeWorldData?.summary?.names || {};
        const key = String(entityId).split(':').slice(1).join(':');
        return {...found, language: found.language || names.etymology?.[found.type]?.[key]?.lang
          || (found.type === 'cultures' && names.languages?.[key]) || null};
      }
      if (String(entityId).startsWith('regions:')) {
        const region = state.landGazetteer?.report?.regions?.find(row => `regions:${row.id}` === entityId);
        if (region) return {id: entityId, type: 'regions', canonical: region.name || region.label,
          kind: region.naming_kind || 'continent',
          language: state.activeWorldData?.summary?.names?.etymology?.physiography?.[region.id]?.lang};
      }
      return null;
    }

    function resolve({bucket, target, name} = {}) {
      if (record(`${bucket}:${target}`)) return `${bucket}:${target}`;
      const registry = state.activeWorldData?.summary?.name_registry || state.activeWorldData?.name_registry || {};
      return (registry.records || []).find(row => row.type === bucket &&
        [row.canonical, row.generated].includes(name))?.id || null;
    }

    function show(entityId, options = {}) {
      // The registry's records wait outside the world record until a flow
      // like this one needs them (web/shared-helpers.js nameRegistry).
      const helpers = globalThis.AtlasHelpers;
      if (!options.record && state.activeWorldData?.name_registry_deferred && helpers?.nameRegistry) {
        const again = () => showNow(entityId, options);
        return helpers.nameRegistry(state, {fetch: request}).then(again, again);
      }
      return showNow(entityId, options);
    }

    function showNow(entityId, options) {
      const found = options.record || record(entityId);
      if (!found || !state.activeWorldId) return false;
      if (open) close();
      session += 1;
      open = {...found, kind: found.kind || {realms: 'realm', continents: 'continent', oceans: 'sea', waters: 'sea',
        rivers: 'river', lakes: 'lake', ranges: 'range', deserts: 'desert'}[found.type] || 'city',
        draft: Boolean(options.draft || (options.onSelect && !found.language)), preview: options.preview};
      doc.getElementById('name-meaning-style').value = 'balanced';
      doc.getElementById('name-meaning-starts').value = '';
      doc.getElementById('name-meaning-language').innerHTML = '<option value="" data-i18n="World language">World language</option>';
      selection = options.onSelect || null;
      afterClose = options.onClose || null;
      returnFocus = doc.activeElement;
      const parent = returnFocus?.closest?.('[role="dialog"][aria-modal="true"]');
      if (parent && parent !== modal()) {
        underlay = {node: parent, inert: parent.inert, hidden: parent.getAttribute('aria-hidden')};
        parent.inert = true;
        parent.setAttribute('aria-hidden', 'true');
      }
      result = null;
      asked = '';
      status = '';
      busy = false;
      shuffle = 0;
      render();
      modal()?.classList.remove('hidden');
      modal()?.setAttribute('aria-hidden', 'false');
      doc.getElementById('name-meaning-words')?.focus();
      if (options.generated) find('', true);
      return true;
    }

    function showDraft({name, kind = 'city'} = {}, onSelect) {
      return show('draft:name', {record: {id: 'draft:name', canonical: name || 'your draft', kind},
        draft: true, generated: true, onSelect});
    }

    function insertInto(input, name = 'your writing') {
      if (!input) return false;
      const world = state.activeWorldId, before = input.value;
      const start = input.selectionStart ?? before.length, end = input.selectionEnd ?? start;
      return showDraft({name}, candidate => {
        if (state.activeWorldId !== world) return;
        // A background lore read can redraw the form while suggestions are
        // open. Find the same field again, without overwriting newer typing.
        const label = input.getAttribute('aria-label');
        const target = input.isConnected ? input : input.id ? doc.getElementById(input.id)
          : label ? [...doc.querySelectorAll('input[aria-label], textarea[aria-label]')]
            .find(node => node.getAttribute('aria-label') === label) : null;
        if (!target || target.value !== before) return;
        target.setRangeText(candidate.name, start, end, 'end');
        target.dispatchEvent(new doc.defaultView.Event('input', {bubbles: true}));
        target.focus();
      });
    }

    function assist(entity, onSelect) {
      const id = resolve(entity);
      return id ? show(id, {generated: true, onSelect: candidate => onSelect({...candidate, entityId: id})})
        : showDraft({name: entity.name, kind: {realms: 'realm', continents: 'continent', oceans: 'sea',
            waters: 'sea', rivers: 'river', lakes: 'lake', ranges: 'range', deserts: 'desert'}[entity.bucket] || 'city'}, onSelect);
    }

    function close() {
      session += 1;
      open = null;
      busy = false;
      modal()?.classList.add('hidden');
      modal()?.setAttribute('aria-hidden', 'true');
      if (underlay) {
        underlay.node.inert = underlay.inert;
        if (underlay.hidden == null) underlay.node.removeAttribute('aria-hidden');
        else underlay.node.setAttribute('aria-hidden', underlay.hidden);
        underlay = null;
      }
      returnFocus?.focus?.();
      returnFocus = null;
      const callback = afterClose;
      afterClose = null;
      selection = null;
      callback?.();
    }

    async function find(meaning, generated = false) {
      if (!open || busy) return;
      asked = String(meaning || '').trim();
      if (!asked && !generated) { status = 'Say what the name should mean.'; render(); return; }
      busy = true;
      status = 'Reading the tongue’s roots…';
      render();
      const world = state.activeWorldId;
      const version = session;
      try {
        const params = new URLSearchParams({entity: open.id, meaning: asked,
          style: doc.getElementById('name-meaning-style')?.value || 'balanced',
          starts: doc.getElementById('name-meaning-starts')?.value || ''});
        if (open.draft) {
          params.set('draft', '1');
          params.set('name', open.canonical);
          params.set('kind', open.kind || 'city');
        }
        // A saved place is named in its own tongue until the author picks another.
        params.set('language', doc.getElementById('name-meaning-language')?.value || '');
        if (generated) {
          params.set('mode', 'generated');
          params.set('seed', String(shuffle++));
        }
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/names/by-meaning?${params}`);
        const body = await response.json();
        if (!response.ok) throw Error(body.error || t('No names could be found.'));
        if (state.activeWorldId !== world || session !== version || !open) return;
        result = body;
        open.own ??= body.language;
        status = body.candidates.length ? '' : 'No names fit these preferences. Try different starting sounds, balanced length or other meaning words.';
      } catch (error) { if (session !== version || state.activeWorldId !== world) return; status = error.message; }
      if (session !== version) return;
      busy = false;
      render();
    }

    async function use(index) {
      const candidate = result?.candidates?.[index];
      if (!open || !candidate || busy || candidate.taken) return;
      if (selection) {
        const pick = selection;
        close();
        pick(candidate);
        return;
      }
      busy = true;
      status = `Naming it ${candidate.name}…`;
      render();
      const version = session;
      const {id, preview} = open;
      const panel = modal();
      if (preview) {
        // Yield the app modal before entering the browser's top layer. The
        // modal observer releases its inert siblings at the microtask boundary.
        panel.classList.add('hidden');
        panel.setAttribute('aria-hidden', 'true');
        await Promise.resolve();
      }
      let chosen = false;
      try { chosen = await (preview || choose)(id, candidate.name, candidate.meaning,
        result.language === open.own ? '' : result.language); }
      catch (_error) { chosen = false; }
      if (session !== version) return;
      busy = false;
      if (chosen) { close(); return; }
      status = preview ? '' : 'The name was not kept; the old one stands.';
      render();
      if (preview) {
        panel.classList.remove('hidden');
        panel.setAttribute('aria-hidden', 'false');
        panel.querySelector(`[data-name-meaning-use="${index}"]`)?.focus();
      }
    }

    async function copyName(button, name) {
      const status = button.closest('article').querySelector('[role="status"]');
      try {
        await doc.defaultView.navigator.clipboard.writeText(name);
        status.textContent = t('Name copied');
      } catch (_) {
        status.textContent = t('Name not copied');
      }
    }

    function render() {
      const panel = modal();
      if (!panel || !open) return;
      const kind = t(open.draft ? 'name' : KIND_WORDS[result?.kind] || 'place');
      const tongue = result?.tongue || t('its tongue');
      panel.querySelector('#name-meaning-title').textContent = t('A new name for {name}', { name: open.canonical });
      panel.querySelector('#name-meaning-intro').textContent = result?.mode === 'generated'
        ? `${t('Suggestions in {tongue}, using its roots for a {kind}. Each shows its meaning and pronunciation. Similar names already in this world are filtered out.', { tongue, kind })}${selection ? ` ${t('Choose one to fill the field, then save when ready.')}` : ''}`
        : result && (open.draft || result.language !== open.own)
        ? t('Build a name in {tongue} from the meaning you want. Each root shows what it can say; the text stays yours to edit.', { tongue })
        : result
        ? t('{name} is a {kind} named in {tongue}. Each word you give is looked up in {tongue}’s own roots, the ones its names are built from.', { name: open.canonical, kind, tongue })
        : t('Say it in plain words: “black harbour”, “iron ford”, “wolf”. Each is looked up in the roots of the tongue {name} is named in, the ones its names are built from.', { name: open.canonical });
      const input = panel.querySelector('#name-meaning-words');
      if (input && doc.activeElement !== input) input.value = asked;
      const language = panel.querySelector('#name-meaning-language');
      language.closest('label').hidden = !open.draft && !(result?.languages?.length > 1);
      if (!busy && result?.languages?.length) {
        language.innerHTML = result.languages.map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`).join('');
        language.value = result.language;
      }
      for (const id of ['name-meaning-style', 'name-meaning-starts', 'name-meaning-language']) {
        panel.querySelector(`#${id}`).disabled = busy;
      }
      panel.querySelector('#name-meaning-find').disabled = busy;
      panel.querySelector('#name-meaning-generate').disabled = busy;
      const cards = (result?.candidates || []).map((candidate, index) => `
        <article class="name-meaning-card">
          <h3>${escapeHtml(candidate.name)}</h3>
          <p class="name-meaning-say">${escapeHtml(candidate.say || '')} <span>${escapeHtml(candidate.ipa || '')}</span></p>
          <p>${escapeHtml(rootsLine(candidate, open.draft))}</p>
          ${candidate.taken ? `<p class="name-meaning-warn">${escapeHtml(t('Already the name of another place in this world.'))}</p>` : ''}
          ${!candidate.taken && candidate.like ? `<p class="name-meaning-warn">${escapeHtml(t('Sounds like {name}, already in this world.', { name: candidate.like }))}</p>` : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-name-meaning-use="${index}"${busy || candidate.taken ? ' disabled' : ''}>${escapeHtml(selection ? t('Put in name field') : open.preview ? t('Preview') : t('Use this name'))}<span class="sr-only"> ${escapeHtml(candidate.name)}</span></button>
          <button type="button" class="btn btn-ghost btn-sm" data-copy-name="${index}">${escapeHtml(t('Copy'))}<span class="sr-only"> ${escapeHtml(candidate.name)}</span></button>
          <span role="status"></span>
        </article>`).join('');
      panel.querySelector('#name-meaning-results').innerHTML = `
        ${notes(result).map(line => `<p class="side-note">${escapeHtml(line)}</p>`).join('')}
        ${cards ? `<div class="name-meaning-grid">${cards}</div>` : ''}
        <p class="side-note" id="name-meaning-status" role="status">${escapeHtml(status)}</p>`;
    }

    doc.addEventListener('click', event => {
      const panel = modal();
      if (!panel || !panel.contains(event.target)) return;
      if (event.target.closest('[data-name-meaning-close]')) close();
      if (event.target.closest('#name-meaning-generate')) find('', true);
      const copy = event.target.closest('[data-copy-name]');
      if (copy) {
        const candidate = result?.candidates?.[Number(copy.dataset.copyName)];
        if (candidate) copyName(copy, candidate.name);
        return;
      }
      const pick = event.target.closest('[data-name-meaning-use]');
      if (pick) use(Number(pick.dataset.nameMeaningUse));
    });
    doc.addEventListener('submit', event => {
      if (event.target?.id !== 'name-meaning-form') return;
      event.preventDefault();
      find(doc.getElementById('name-meaning-words')?.value);
    });

    return Object.freeze({show, showDraft, assist, insertInto, close, resolve, isOpen: () => Boolean(open)});
  }

  return {create, rootsLine, notes};
}));
