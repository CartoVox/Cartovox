/* Candidate comparison and build controls shared by the two planar workshops. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const element = (tag, text) => {
    const node = document.createElement(tag);
    if (text) node.textContent = t(text);
    return node;
  };

  function button(label, action) {
    const node = element('button', label);
    node.type = 'button';
    node.className = 'btn btn-ghost';
    node.addEventListener('click', action);
    return node;
  }

  function attach({ring, form, dialog, results, brief, footer, close, submit, batch, status, payload}) {
    const views = ring ? [['image', 'Unrolled belt'], ['portrait', 'Ring view']]
      : [['image', 'Relief'], ['outline', 'Land and water']];
    const buildError = ring ? 'The ringworld could not be built.' : 'The flat world could not be built.';
    const cards = element('div');
    cards.className = 'ringworld-cards';
    status.setAttribute('role', 'status');
    const candidates = [];
    let selected = null;
    let nextSeed;
    let searching = false;
    let stopped = false;
    let revision = 0;
    let building = false;
    const search = button('Find candidates', runSearch);
    const stop = button('Stop search', () => {
      stopped = true;
      stop.disabled = true;
      status.textContent = t('Stopping…');
    });
    const sort = element('select');
    for (const [value, title] of [['seed', 'Seed'], ['coast_km', 'Coastline'], ['peak_m', 'Highest point'],
      ['land_fraction', 'Land share']]) sort.add(new Option(t(title), value));
    sort.setAttribute('aria-label', t('Sort by'));
    const sortLabel = element('label', 'Sort by');
    sortLabel.append(sort);
    const view = element('select');
    for (const [value, label] of views) {
      view.add(new Option(t(label), value));
    }
    view.setAttribute('aria-label', t('Preview'));
    view.addEventListener('change', render);
    const filters = element('details');
    filters.className = 'ringworld-filters';
    filters.append(element('summary', 'Filters'));
    function minimum(label) {
      const field = element('label', label);
      const input = element('input');
      Object.assign(input, {type: 'number', min: 0, step: 1, placeholder: '0'});
      field.append(input);
      filters.append(field);
      input.addEventListener('input', render);
      return input;
    }
    const coast = minimum('Minimum coastline (km)');
    const peak = minimum('Minimum peak elevation (m)');
    const matches = element('output');
    filters.append(matches);
    const inspect = element('figure');
    inspect.className = 'ringworld-inspect';
    const shortlist = button('Shortlist', () => {
      shortlist.setAttribute('aria-pressed', String(shortlist.getAttribute('aria-pressed') !== 'true'));
      render();
    });
    shortlist.setAttribute('aria-pressed', 'false');
    sort.addEventListener('change', render);
    const chosen = element('output');
    const tools = element('div');
    tools.className = 'ringworld-toolbar';
    tools.append(search, stop, sortLabel, view, shortlist);
    results.append(element('h3', 'Search results'), tools, filters, status, inspect, cards);
    footer.prepend(chosen);
    const headers = {'Content-Type': 'application/json'};
    async function readResponse(response, errorKey) {
      const result = await response.json().catch(() => { throw new Error(t(errorKey)); });
      if (!response.ok) throw new Error(window.AtlasInterfaceLanguage?.say(result.i18n?.error, result.error)
        || result.error || t(errorKey));
      return result;
    }

    function controls() {
      search.disabled = searching || building;
      search.textContent = t(candidates.length ? 'Find more candidates' : 'Find candidates');
      stop.hidden = !searching;
      submit.disabled = searching || building;
      chosen.textContent = selected ? t('Selected seed {seed}', {seed: selected.seed}) : t('Build directly or choose a candidate.');
    }

    function render() {
      const focused = document.activeElement;
      const matching = candidates.filter(row => row.coast_km >= (coast.valueAsNumber || 0)
        && (!peak.value || row.peak_m >= peak.valueAsNumber));
      matches.textContent = t('{matches} of {count} match', {matches: matching.length, count: candidates.length});
      const visible = matching.filter(row => shortlist.getAttribute('aria-pressed') !== 'true' || row.kept);
      if (sort.value !== 'seed') visible.sort((a, b) => b[sort.value] - a[sort.value]);
      else visible.sort((a, b) => a.seed - b.seed);
      inspect.hidden = !selected;
      inspect.replaceChildren();
      if (selected) {
        const image = element('img');
        image.src = selected[view.value];
        image.alt = t('Seed {seed}', {seed: selected.seed});
        const caption = element('figcaption');
        caption.textContent = t('Selected seed {seed}', {seed: selected.seed});
        inspect.append(image, caption);
      }
      cards.replaceChildren();
      for (const row of visible) {
        const card = element('article');
        const img = element('img');
        img.src = row[view.value];
        img.alt = t('Seed {seed}', {seed: row.seed});
        const title = element('h4');
        title.textContent = t('Seed {seed}', {seed: row.seed});
        const facts = element('dl');
        for (const [key, value] of [['Land share', (row.land_fraction * 100).toFixed(1) + '%'],
          ['Coastline', row.coast_km.toLocaleString() + ' km'], ['Highest point', row.peak_m.toLocaleString() + ' m']]) {
          const fact = element('dd');
          fact.textContent = value;
          facts.append(element('dt', key), fact);
        }
        const select = button(row === selected ? 'Selected' : 'Select', () => { selected = selected === row ? null : row; render(); });
        const keep = button('Favourite', () => { row.kept = !row.kept; render(); });
        for (const [node, pressed, action] of [[select, row === selected, 'select'], [keep, row.kept, 'keep']]) {
          node.setAttribute('aria-pressed', String(Boolean(pressed)));
          node.dataset.control = action + row.seed;
        }
        card.dataset.selected = String(row === selected);
        card.append(img, title, facts, select, keep);
        cards.append(card);
      }
      if (!visible.length) cards.append(element('p', candidates.length ? 'No candidates match this filter' :
        (ring ? 'Search for belts to compare their terrain.' : 'Search for flat worlds to compare their terrain.')));
      if (focused?.dataset.control) cards.querySelector('[data-control="' + focused.dataset.control + '"]')?.focus();
      controls();
    }

    async function runSearch() {
      if (searching || building || !form.reportValidity()) return;
      const body = payload();
      const requested = Number(batch.value);
      nextSeed ??= body.seed ?? (crypto.getRandomValues(new Uint32Array(1))[0] % 2147483648);
      const version = revision;
      searching = true;
      stopped = stop.disabled = false;
      controls();
      let completed = 0;
      status.textContent = t('Finding candidates…');
      try {
        for (; completed < requested && !stopped; completed++) {
          const json = JSON.stringify({...body, seed: nextSeed});
          const response = ring ? await fetch('/api/ringworld/candidate', {method: 'POST', headers, body: json})
            : await fetch('/api/flat-world/candidate', {method: 'POST', headers, body: json});
          const row = await readResponse(response, 'The candidates could not be drawn.');
          if (version !== revision) return;
          nextSeed = (row.seed + 1) % 2147483648;
          candidates.push(row);
          render();
          status.textContent = t('Candidates found: {count}', {count: candidates.length});
        }
      } catch (error) {
        if (version === revision) status.textContent = error.message || t('The candidates could not be drawn.');
      } finally {
        searching = false;
        controls();
      }
    }

    function reset() {
      revision++;
      stopped = true;
      candidates.length = 0;
      selected = nextSeed = null;
      status.textContent = '';
      shortlist.setAttribute('aria-pressed', 'false');
      render();
    }
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (searching || building) return;
      const body = payload();
      if (selected) body.seed = selected.seed;
      building = true;
      brief.inert = true;
      results.inert = true;
      close.disabled = true;
      controls();
      try {
        const response = await fetch('/api/flat-world/build', {method: 'POST', headers, body: JSON.stringify(body)});
        const result = await readResponse(response, buildError);
        if (!ring && form.elements.seed.value === '') form.elements.seed.value = result.seed ?? body.seed ?? '';
        dialog.close();
        if (ring) dialog.remove();
        else reset();
        const bridge = window.AtlasEditorBridge;
        if (result.world_id && bridge?.attachJob) {
          const job = {kind: 'generation', startText: t(ring ? 'Building the ringworld…' : 'Building the flat world…'),
            subtitle: t(ring ? 'Ringworld' : 'Flat world (experimental)')};
          if (!ring) job.doneText = t('The flat world is in your Library. View world opens it on the World map.');
          bridge.attachJob(result.world_id, job);
        } else bridge?.followJob?.();
      } catch (error) {
        status.textContent = error.message || t(buildError);
      } finally {
        building = close.disabled = brief.inert = results.inert = false;
        controls();
      }
    });
    dialog.addEventListener('cancel', event => { if (building) event.preventDefault(); });
    dialog.addEventListener('close', () => { stopped = true; });
    render();
    return {reset, busy: () => building};
  }

  window.AtlasPlanarWorkshop = Object.freeze({attach});
})();
