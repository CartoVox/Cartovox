/* The world-local editor behind the Species & varieties map. */
(function attachAuthorSpecies(root) {
  'use strict';

  const t = (key, data) => root.AtlasInterfaceLanguage?.t?.(key, data) || key;
  const MODES = ['realistic', 'balanced', 'flexible'];
  const modeLabel = mode => ({
    realistic: t('Very realistic'), balanced: t('Balanced'), flexible: t('Very flexible'),
  })[mode] || t('Balanced');

  const KINDS = () => [['plant', t('Plant')], ['animal', t('Animal')], ['sea', t('Sea creature')],
    ['fungus', t('Fungus')], ['parasite', t('Parasite')]];
  const DOMAINS = () => [['land', t('Land')], ['sea', t('Sea')]];
  const RELATIONS = () => [['eats', t('Eats')], ['eaten_by', t('Eaten by')],
    ['host', t('Needs this host')], ['hosts', t('Hosts this parasite')],
    ['pollinated_by', t('Pollinated by')], ['spread_by', t('Spread by')], ['depends_on', t('Depends on')]];
  const SPREAD = () => [['wind', t('Wind')], ['animal', t('Animal')], ['water', t('Water')],
    ['runners', t('Runners')]];
  const SEASONS = () => [['spring', t('Spring')], ['summer', t('Summer')], ['autumn', t('Autumn')],
    ['winter', t('Winter')], ['all', t('All year')]];
  const LAND_BANDS = () => [['temp_annual', t('Annual temperature ({unit})', { unit: root.AtlasUnits.unit('temperature-c', 'metric') })],
    ['temp_coldest', t('Coldest month ({unit})', { unit: root.AtlasUnits.unit('temperature-c', 'metric') })], ['temp_warmest', t('Warmest month ({unit})', { unit: root.AtlasUnits.unit('temperature-c', 'metric') })],
    ['precip', t('Annual rain (mm)')], ['elevation', t('Elevation (m)')], ['canopy', t('Canopy share (0–1)')]];
  const SEA_BANDS = () => [['sst', t('Sea temperature ({unit})', { unit: root.AtlasUnits.unit('temperature-c', 'metric') })], ['sst_coldest', t('Coldest sea temperature ({unit})', { unit: root.AtlasUnits.unit('temperature-c', 'metric') })],
    ['depth', t('Water depth (m)')], ['productivity', t('Sea productivity (0–1)')]];
  const LAND_FACTORS = () => [['slope_min', t('Minimum slope (rise/run)')],
    ['slope_max', t('Maximum slope (rise/run)')], ['fertility', t('How much fertile soil matters (0–1)')]];
  const SEA_FACTORS = () => [['ice_max', t('Maximum sea ice cover (0–1)')]];
  const WATER = () => [['needs', t('Needs nearby water')], ['oasis', t('Rain or nearby water')],
    ['likes', t('Prefers nearby water')], ['irrigated', t('Uses irrigation')],
    ['watered', t('Needs a river, spring or oasis')], ['wetland', t('Wetlands only')]];

  const HABITAT_PRESETS = () => [
    ['wetland', t('Wetland'), { water: 'wetland' }],
    ['forest', t('Forest'), { canopy: [0.55, null] }],
    ['grassland', t('Grassland'), { canopy: [null, 0.25], precip: [275, 1100] }],
    ['desert', t('Desert'), { canopy: [null, 0.2], precip: [null, 250] }],
    ['mountain', t('Mountain'), { elevation: [1600, null], slope_min: 0.2 }],
    ['coast', t('Coast'), { coast: true }],
    ['polar', t('Polar'), { temp_warmest: [null, 12] }],
    ['open-sea', t('Open sea'), { depth: [200, 3500] }, 'sea'],
    ['deep-sea', t('Deep sea'), { depth: [2500, null] }, 'sea'],
  ];
  const broadRangeWarning = () => t('This species lives almost everywhere. Give it a more specific habitat.');

  function create({ document: doc, worldId, request, escapeHtml: escape, onApply, onBiome, onSignatureEdit }) {
    const panel = doc.getElementById('wildlife-editor');
    if (!panel) return null;
    const form = panel.querySelector('form');
    const title = panel.querySelector('#wildlife-title');
    const fields = form.querySelector('[data-wildlife-fields]');
    const status = panel.querySelector('[role="status"]');
    const submit = form.querySelector('[type="submit"]');
    const close = panel.querySelector('[data-panel-close]');
    let visit = 0;
    let session = null;
    let draft = null;
    let busy = false;

    const options = (rows, current) => rows.map(([key, label]) =>
      `<option value="${escape(key)}"${key === current ? ' selected' : ''}>${escape(label)}</option>`).join('');
    const choice = (label, name, rows, current, optional = false) => `
      <label><span>${escape(label)}</span><select name="${name}">${optional
        ? options([['', t('None')]], current) : ''}${options(rows, current)}</select></label>`;
    const input = (label, name, value, attrs = '') => `
      <label><span>${escape(label)}</span><input name="${name}" value="${escape(value ?? '')}" ${attrs}></label>`;
    const tick = (label, name, checked) => `
      <label class="wildlife-check"><input type="checkbox" name="${name}"${checked ? ' checked' : ''}>
        <span>${escape(label)}</span></label>`;

    const needsPreset = () => session?.action === 'add' && !session.preset;

    function setBusy(value) {
      busy = value;
      submit.disabled = value || !session || needsPreset();
      fields.disabled = value;
      close.disabled = value && Boolean(session);
    }

    function render() {
      const mode = session.mode;
      const preset = session.action === 'add' ? `
        <label><span>${escape(t('Habitat preset'))}</span>
          <select name="habitat-preset">
            <option value="" disabled${session.preset ? '' : ' selected'}>${escape(t('Choose a habitat preset'))}</option>
            ${options(HABITAT_PRESETS(), session.preset)}
          </select>
        </label>` : '';
      const slider = `
        <label class="wildlife-ecosystem"><span>${escape(t('Ecosystem realism'))}</span>
          <input type="range" name="mode" min="0" max="2" step="1" value="${MODES.indexOf(mode)}"
                 aria-valuetext="${escape(modeLabel(mode))}" aria-describedby="wildlife-ecosystem-scope">
        </label>
        <ol class="wildlife-ecosystem-stops">
          ${MODES.map(stop => `<li data-wildlife-mode-stop="${stop}" aria-current="${stop === mode}">${escape(modeLabel(stop))}</li>`).join('')}
        </ol>
        <p id="wildlife-ecosystem-scope" class="side-note">${escape(t('Applies to every species in this world.'))}</p>
        <p class="side-note">${escape(t('Realistic requires overlapping partners. Balanced thins the range. Flexible uses habitat alone. These are static suitability maps.'))}</p>`;
      if (needsPreset()) {
        fields.innerHTML = slider + preset + (globalThis.AtlasFoodWeb
          ? `<button type="button" class="text-btn" data-wildlife-food-web
              title="${escape(t('Who eats whom here, and what would follow if a species vanished or arrived'))}">${escape(t('Food web'))}</button>` : '');
        return;
      }
      if (!draft) {
        fields.innerHTML = slider + (globalThis.AtlasFoodWeb
          ? `<button type="button" class="text-btn" data-wildlife-food-web
              title="${escape(t('Who eats whom here, and what would follow if a species vanished or arrived'))}">${escape(t('Food web'))}</button>` : '');
        return;
      }
      const sea = draft.domain === 'sea';
      const bands = sea ? SEA_BANDS() : LAND_BANDS();
      const factors = sea ? SEA_FACTORS() : LAND_FACTORS();
      const peers = [...session.data.species, ...session.data.builtins].filter(row => row.id !== draft.id)
        .map(row => [row.id, row.id.startsWith('author_') ? row.name : t(row.name)])
        .sort((a, b) => a[1].localeCompare(b[1], doc.documentElement.lang || undefined));
      const existing = session.data.species.some(row => row.id === draft.id);
      const dependants = session.data.species
        .filter(row => row.links.some(link => link.target === draft.id)).map(row => row.name);
      fields.innerHTML = `
        ${slider}
        ${preset}
        ${session.broadRange ? `<p class="side-note">${escape(broadRangeWarning())}</p>` : ''}
        ${input(t('Name'), 'name', draft.name, 'required maxlength="80"')}
        <div class="wildlife-pair">
          ${choice(t('Kind'), 'kind', KINDS(), draft.kind)}
          ${choice(t('Habitat'), 'domain', DOMAINS(), draft.domain)}
        </div>
        ${input(t('Description'), 'note', draft.note, 'maxlength="600"')}
        ${input(t('Uses (separated by commas)'), 'uses', draft.uses.join(', '), 'maxlength="780"')}
        <details class="wildlife-group"><summary>${escape(t('Habitat requirements'))}</summary>
          <p class="side-note">${escape(t('Leave bounds blank to allow any value.'))}</p>
          ${bands.map(([key, label]) => `
            <div class="wildlife-bound">
              <span>${escape(label)}</span>
              ${input(t('Minimum'), `min-${key}`, draft.envelope[key]?.[0], 'type="number" step="any"')}
              ${input(t('Maximum'), `max-${key}`, draft.envelope[key]?.[1], 'type="number" step="any"')}
            </div>`).join('')}
          ${factors.map(([key, label]) => input(label, key, draft.envelope[key], 'type="number" step="any"')).join('')}
          ${sea ? '' : `${choice(t('Water'), 'water', WATER(), draft.envelope.water, true)}
            ${tick(t('Only near the coast'), 'coast', draft.envelope.coast)}
            ${tick(t('Needs well-drained ground'), 'drainage', draft.envelope.drainage)}`}
        </details>
        <details class="wildlife-group" ${draft.links.length ? 'open' : ''}><summary>${escape(t('Relationships'))}</summary>
          ${draft.links.map((link, index) => `
            <div class="wildlife-link">
              ${choice(t('Relationship'), `relation-${index}`, RELATIONS(), link.relation)}
              ${choice(t('Species'), `target-${index}`, peers, link.target, true)}
              <button type="button" class="icon-btn" data-wildlife-remove-link="${index}"
                aria-label="${escape(t('Remove relationship'))}">×</button>
            </div>`).join('')}
          <button type="button" class="text-btn" data-wildlife-add-link
            ${draft.links.length >= session.data.links_limit ? 'disabled' : ''}>${escape(t('Add relationship'))}</button>
        </details>
        ${draft.kind === 'plant' ? `
          <details class="wildlife-group"><summary>${escape(t('Plant traits'))}</summary>
            ${choice(t('Spread'), 'spread', SPREAD(), draft.spread, true)}
            ${choice(t('Flowering season'), 'flowering', SEASONS(), draft.flowering, true)}
            ${choice(t('Fruiting season'), 'fruiting', SEASONS(), draft.fruiting, true)}
            ${input(t('Fruit'), 'fruit', draft.fruit, 'maxlength="80"')}
          </details>` : ''}
        ${globalThis.AtlasFoodWeb ? `<button type="button" class="text-btn" data-wildlife-food-web
          title="${escape(t('Who eats whom here, and what would follow if a species vanished or arrived'))}">${escape(t('Food web'))}</button>` : ''}
        ${onBiome && existing && draft.domain === 'land' ? `<button type="button" class="text-btn"
          data-wildlife-make-biome>${escape(t('Make your own biome'))}</button>` : ''}
        ${existing ? `<button type="submit" name="remove" class="text-btn wildlife-delete"
            ${dependants.length ? 'disabled' : ''}>${escape(t('Remove species'))}</button>` : ''}
        ${dependants.length ? `<p class="side-note">${escape(t('Used by {names}', { names: dependants.join(', ') }))}</p>` : ''}
      `;
    }

    function read() {
      const values = new FormData(form);
      session.mode = MODES[Number(values.get('mode'))];
      if (!draft || needsPreset()) return;
      const sea = draft.domain === 'sea';
      const envelope = {};
      const number = key => values.get(key) === '' ? null : Number(values.get(key));
      for (const [key] of sea ? SEA_BANDS() : LAND_BANDS()) {
        const low = number(`min-${key}`), high = number(`max-${key}`);
        if (low !== null || high !== null) envelope[key] = [low, high];
      }
      for (const [key] of sea ? SEA_FACTORS() : LAND_FACTORS()) {
        const value = number(key);
        if (value !== null) envelope[key] = value;
      }
      for (const key of ['water', 'coast', 'drainage']) {
        if (values.get(key)) envelope[key] = key === 'water' ? values.get(key) : true;
      }
      const domain = values.get('kind') === 'sea' ? 'sea' : values.get('domain');
      Object.assign(draft, {
        name: values.get('name'), note: values.get('note'),
        kind: values.get('kind'), domain,
        uses: values.get('uses').split(',').map(use => use.trim()).filter(Boolean),
        envelope: domain === draft.domain ? envelope : {},
        links: draft.links.map((link, index) => ({
          relation: values.get(`relation-${index}`), target: values.get(`target-${index}`),
        })),
      });
      for (const key of ['spread', 'flowering', 'fruiting', 'fruit']) {
        draft[key] = values.get(key) || '';
      }
    }

    async function open(action, key, broadRange = false) {
      const id = worldId();
      if (!id || busy) return;
      const turn = ++visit;
      const path = `/api/worlds/${encodeURIComponent(id)}/wildlife`;
      const heading = action === 'rules' ? 'Ecosystem realism' : action === 'edit' ? 'Edit species' : 'New species';
      const submitLabel = action === 'rules' ? 'Apply' : action === 'edit' ? 'Save species' : 'Add species';
      title.dataset.i18n = heading;
      title.textContent = t(heading);
      submit.dataset.i18n = submitLabel;
      submit.textContent = t(submitLabel);
      draft = null;
      session = null;
      fields.replaceChildren();
      status.textContent = t('Reading species…');
      if (!panel.open) panel.showModal();
      setBusy(true);
      try {
        const response = await request(path, { cache: 'no-store' });
        const data = await response.json();
        if (turn !== visit || id !== worldId()) return;
        if (!response.ok) throw new Error(data.error);
        session = { id, path, data, action, mode: data.ecosystem_mode, broadRange };
        const original = data.species.find(row => row.id === key);
        if (action === 'edit' && original) draft = structuredClone(original);
        if (action === 'add' || action === 'duplicate') {
          const template = action === 'duplicate' && (original || data.builtins.find(row => row.id === key));
          draft = template ? structuredClone(template) : {
            kind: 'plant', domain: 'land', name: '', note: '', uses: [], envelope: {},
          };
          draft.id = `author_${root.crypto.randomUUID().replaceAll('-', '')}`;
          draft.links ||= [];
          if (template && !original) {
            draft.name = t(template.name);
            draft.note = t(template.note);
          }
        }
        render();
        status.textContent = '';
      } catch (error) {
        if (turn === visit) status.textContent = error.message;
      } finally {
        if (turn === visit) {
          setBusy(false);
          if (session) {
            read();
            session.opened = JSON.stringify([session.mode, draft]);
          }
          fields.querySelector(needsPreset() ? '[name="habitat-preset"]' : '[name="name"]')?.focus();
        }
      }
    }

    fields.addEventListener('input', event => {
      if (event.target.name !== 'mode') return;
      const mode = MODES[Number(event.target.value)];
      event.target.setAttribute('aria-valuetext', modeLabel(mode));
      for (const stop of fields.querySelectorAll('[data-wildlife-mode-stop]')) {
        stop.setAttribute('aria-current', String(stop.dataset.wildlifeModeStop === mode));
      }
    });
    fields.addEventListener('change', event => {
      if (session?.action === 'add' && event.target.name === 'habitat-preset') {
        const preset = HABITAT_PRESETS().find(([id]) => id === event.target.value);
        if (!preset) return;
        read();
        const [id, , envelope, domain = 'land'] = preset;
        const focus = needsPreset() ? 'name' : 'habitat-preset';
        if (draft.domain !== domain) draft.kind = domain === 'sea' ? 'sea' : 'plant';
        Object.assign(draft, { envelope, domain });
        session.preset = id;
        render();
        setBusy(false);
        fields.querySelector(`[name="${focus}"]`)?.focus();
        return;
      }
      if (draft && ['domain', 'kind'].includes(event.target.name)) {
        const name = event.target.name;
        read();
        render();
        fields.querySelector(`[name="${name}"]`)?.focus();
      }
    });
    fields.addEventListener('click', event => {
      if (event.target.closest('[data-wildlife-food-web]')) {
        const species = draft && session?.data?.species?.some(row => row.id === draft.id) ? draft.id : '';
        globalThis.AtlasFoodWeb?.open({ document: doc, fetch: request, worldId: session?.id || worldId(), species });
        return;
      }
      if (event.target.closest('[data-wildlife-make-biome]')) {
        const signature = draft.id;
        panel.close();
        onBiome(signature);
        return;
      }
      const action = event.target.closest('[data-wildlife-add-link], [data-wildlife-remove-link]');
      if (!action || !draft) return;
      read();
      if (action.hasAttribute('data-wildlife-add-link')) {
        if (draft.links.length < session.data.links_limit) draft.links.push({ relation: 'eats', target: '' });
      } else {
        draft.links.splice(Number(action.dataset.wildlifeRemoveLink), 1);
      }
      render();
      fields.querySelector('[data-wildlife-add-link]')?.focus();
    });
    close.addEventListener('click', () => panel.close());
    panel.addEventListener('cancel', event => {
      if (session && busy) event.preventDefault();
    });
    const changed = () => {
      if (!session || busy) return false;
      read();
      return session.opened !== undefined && JSON.stringify([session.mode, draft]) !== session.opened;
    };
    root.CartoVoxClose?.guard(panel, changed);
    panel.addEventListener('close', () => {
      visit++;
      setBusy(false);
      session = null;
    });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (!session || needsPreset() || busy || session.id !== worldId()) return;
      const { id, path, data } = session;
      const removed = event.submitter?.name === 'remove';
      read();
      if (draft?.links.some(link => !link.target) && !removed) {
        status.textContent = t('Choose a species for each relationship.');
        return;
      }
      const rows = [...data.species];
      if (draft) {
        const at = rows.findIndex(row => row.id === draft.id);
        if (removed) rows.splice(at, 1);
        else if (at === -1) rows.push(draft);
        else rows[at] = draft;
      }
      const turn = visit;
      setBusy(true);
      status.textContent = t('Saving species rules…');
      try {
        const body = { species: rows, ecosystem_mode: session.mode, revision: data.revision };
        const response = await request(path, { method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body) });
        const saved = await response.json();
        if (turn !== visit || worldId() !== id) return;
        const selected = removed ? null : draft?.id;
        if (saved.reason === 'signature_rebuild' && onSignatureEdit) {
          if (await onSignatureEdit(id, body, () => onApply(id, selected))) panel.close();
          else status.textContent = '';
          return;
        }
        if (!response.ok) throw new Error(saved.error);
        // Refresh the map options and the drawing from this saved rules revision.
        panel.close();
        await onApply(id, selected, saved);
      } catch (error) {
        if (turn === visit) status.textContent = error.message;
      } finally {
        if (turn === visit) setBusy(false);
      }
    });
    return { open };
  }

  root.AtlasAuthorSpecies = { create, modeLabel };
}(globalThis));
