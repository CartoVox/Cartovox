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

  const KIND_WORDS = {city: 'town', realm: 'realm', river: 'river', lake: 'lake', range: 'mountain range',
    desert: 'desert', continent: 'continent', sea: 'sea', forest: 'forest', bay: 'bay', gulf: 'gulf'};

  /* "Varg ‘wolf’ for wolf · Hav ‘the open sea’, the nearest to harbour". */
  function rootsLine(candidate) {
    return (candidate?.roots || []).map(part => {
      const said = `${part.form} ‘${part.meaning}’`;
      if (part.match === 'added') return `${said}, for the kind of place`;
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
    const modal = () => doc.getElementById('name-meaning-modal');

    function record(entityId) {
      const registry = state.activeWorldData?.summary?.name_registry || state.activeWorldData?.name_registry || {};
      return (registry.records || []).find(row => row.id === entityId) || null;
    }

    function show(entityId) {
      const found = record(entityId);
      if (!found || !state.activeWorldId) return false;
      open = found;
      result = null;
      asked = '';
      status = '';
      render();
      modal()?.classList.remove('hidden');
      modal()?.setAttribute('aria-hidden', 'false');
      doc.getElementById('name-meaning-words')?.focus();
      return true;
    }

    function close() {
      open = null;
      modal()?.classList.add('hidden');
      modal()?.setAttribute('aria-hidden', 'true');
    }

    async function find(meaning) {
      if (!open || busy) return;
      asked = String(meaning || '').trim();
      if (!asked) { status = 'Say what the name should mean.'; render(); return; }
      busy = true;
      status = 'Reading the tongue’s roots…';
      render();
      const world = state.activeWorldId;
      try {
        const params = new URLSearchParams({entity: open.id, meaning: asked});
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/names/by-meaning?${params}`);
        const body = await response.json();
        if (!response.ok) throw Error(body.error || 'No names could be found.');
        if (state.activeWorldId !== world || !open) return;
        result = body;
        status = body.candidates.length ? '' : 'Nothing in the tongue could be joined into a name for that. Try other words.';
      } catch (error) { status = error.message; }
      busy = false;
      render();
    }

    async function use(index) {
      const candidate = result?.candidates?.[index];
      if (!open || !candidate || busy) return;
      busy = true;
      status = `Naming it ${candidate.name}…`;
      render();
      const chosen = await choose(open.id, candidate.name, candidate.meaning);
      busy = false;
      if (chosen) { close(); return; }
      status = 'The name was not kept; the old one stands.';
      render();
    }

    function render() {
      const panel = modal();
      if (!panel || !open) return;
      const kind = KIND_WORDS[result?.kind] || 'place';
      const tongue = result?.tongue || 'its tongue';
      panel.querySelector('#name-meaning-title').textContent = `A name for ${open.canonical} that means…`;
      panel.querySelector('#name-meaning-intro').textContent = result
        ? `${open.canonical} is a ${kind} named in ${tongue}. Each word you give is looked up in ${tongue}’s own roots, the ones its names are built from.`
        : `Say it in plain words: “black harbour”, “iron ford”, “wolf”. Each is looked up in the roots of the tongue ${open.canonical} is named in, the ones its names are built from.`;
      const input = panel.querySelector('#name-meaning-words');
      if (input && doc.activeElement !== input) input.value = asked;
      panel.querySelector('#name-meaning-find').disabled = busy;
      const cards = (result?.candidates || []).map((candidate, index) => `
        <article class="name-meaning-card">
          <h3>${escapeHtml(candidate.name)}</h3>
          <p class="name-meaning-say">${escapeHtml(candidate.say || '')} <span>${escapeHtml(candidate.ipa || '')}</span></p>
          <p>${escapeHtml(rootsLine(candidate))}</p>
          ${candidate.taken ? `<p class="name-meaning-warn">Already the name of another place in this world.</p>` : ''}
          ${!candidate.taken && candidate.like ? `<p class="name-meaning-warn">Sounds like ${escapeHtml(candidate.like)}, already in this world.</p>` : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-name-meaning-use="${index}"${busy || candidate.taken ? ' disabled' : ''}>Use this name</button>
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
      const pick = event.target.closest('[data-name-meaning-use]');
      if (pick) use(Number(pick.dataset.nameMeaningUse));
    });
    doc.addEventListener('submit', event => {
      if (event.target?.id !== 'name-meaning-form') return;
      event.preventDefault();
      find(doc.getElementById('name-meaning-words')?.value);
    });

    return Object.freeze({show, close, isOpen: () => Boolean(open)});
  }

  return {create, rootsLine, notes};
}));
