/* Your own biomes, and the rules of the world as a sharing code.

   An author's biome (world/custom_biomes.py) is a name, a colour, a map
   symbol, what grows there, a priority and the climate it grows in. The
   editor here keeps a list of them for Create's Advanced sheet (Rules of the
   world) and for a built world's Climate Lab, where applying rebuilds the
   world under them (POST /api/worlds/<id>/rules-apply). A set of rules, with
   its biomes, also travels as a short code an author can paste into another
   copy of CartoVox: CVXR1.<base64 of the rules file>.<checksum>. */
(function attachAtlasCustomBiomes(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCustomBiomes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function customBiomesModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    const fill = (key, values = {}) => String(key).replace(/\{(\w+)\}/g,
      (match, name) => (name in values ? String(values[name]) : match));
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? fill(key, values);
    const plainEscape = value => String(value ?? '').replace(/[&<>"']/g,
      c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[c]));

    // The same bounds as world/custom_biomes.py.
    const MAX_BIOMES = 12;
    const NAME_MAX = 40;
    const DESCRIPTION_MAX = 400;
    const KINDS = Object.freeze([
      ['broadleaf_forest', 'Broadleaf forest'], ['conifer_forest', 'Conifer forest'],
      ['rainforest', 'Rainforest'], ['woodland', 'Open woodland'], ['shrubland', 'Shrubland'],
      ['grassland', 'Grassland'], ['desert', 'Desert'], ['tundra', 'Tundra'],
      ['wetland', 'Wetland'], ['bare_rock', 'Bare rock'], ['ice', 'Ice'],
    ]);
    const SYMBOLS = Object.freeze([
      ['none', 'No symbol'], ['broadleaf', 'Broadleaf trees'], ['conifer', 'Conifers'],
      ['palm', 'Palms'], ['grass', 'Grass'], ['shrub', 'Shrubs'], ['reed', 'Reeds'],
      ['dune', 'Dunes'], ['rock', 'Rocks'], ['snow', 'Snow'], ['mushroom', 'Mushrooms'],
      ['crystal', 'Crystals'], ['flower', 'Flowers'], ['bone', 'Bones'],
    ]);
    const FAMILIES = Object.freeze([
      ['forest', 'Forests'], ['grassland', 'Grass and scrub'], ['desert', 'Deserts'],
      ['cold', 'Cold country'], ['wetland', 'Wetlands'],
    ]);
    const MATCH = Object.freeze([
      ['climate', 'Climate'], ['species', 'Signature species'],
      ['both', 'Climate and signature species'],
    ]);
    // Each climate bound, its label and its step.
    const ENVELOPE = Object.freeze([
      ['temp_mean_c', 'Mean year ({unit})', 1], ['temp_warmest_c', 'Warmest month ({unit})', 1],
      ['temp_coldest_c', 'Coldest month ({unit})', 1], ['rain_mm', 'Rain a year (mm)', 50],
      ['seasonality', 'How seasonal the rain is (0–1)', 0.05],
      ['elevation_m', 'Height (m)', 100], ['wetness', 'How wet the soil stays (0–1)', 0.05],
    ]);
    const DEFAULT_COLOURS = ['#7a8f4a', '#8c5a7a', '#4f7f8f', '#b08a4a', '#5e6f9a', '#9a6a4a',
      '#6a9a6a', '#a07aa0', '#7a7a50', '#4a8a7a', '#9a8f6a', '#6a5a8a'];

    const SLOT = /^custom_(?:[1-9]|1[0-2])$/;
    const HEX = /^#?([0-9a-f]{6})$/i;

    function clampNumber(value, lo, hi) {
      if (value === '' || value === null || value === undefined || typeof value === 'boolean') return null;
      const number = Number(value);
      if (!Number.isFinite(number)) return null;
      return Math.min(Math.max(number, lo), hi);
    }

    /* A list of biomes as the server keeps them, with the same bounds: the
       server checks again whatever it is sent. */
    function normalise(list) {
      const rows = [];
      const taken = new Set();
      (Array.isArray(list) ? list : []).forEach((item) => {
        if (!item || typeof item !== 'object' || rows.length >= MAX_BIOMES) return;
        const name = String(item.name || '').replace(/\s+/g, ' ').trim().slice(0, NAME_MAX);
        if (!name) return;
        let id = String(item.id || '');
        if (!SLOT.test(id) || taken.has(id)) id = '';
        else taken.add(id);
        const kinds = KINDS.map(row => row[0]);
        const symbols = SYMBOLS.map(row => row[0]);
        const families = FAMILIES.map(row => row[0]);
        const envelope = {};
        ENVELOPE.forEach(([key]) => {
          const bound = item.envelope?.[key] || {};
          let low = clampNumber(bound.min, -1e6, 1e6);
          let high = clampNumber(bound.max, -1e6, 1e6);
          if (low !== null && high !== null && low > high) [low, high] = [high, low];
          if (low !== null || high !== null) envelope[key] = { min: low, max: high };
        });
        const priority = Math.round(clampNumber(item.priority, 1, 9) ?? 5);
        const colour = HEX.exec(String(item.colour || item.color || ''));
        const match = MATCH.some(([key]) => key === item.match) ? item.match : 'climate';
        const signatures = Array.isArray(item.signature_species) ? item.signature_species : [];
        rows.push({
          id,
          name,
          colour: colour ? `#${colour[1].toLowerCase()}` : DEFAULT_COLOURS[rows.length % DEFAULT_COLOURS.length],
          symbol: symbols.includes(item.symbol) ? item.symbol : 'none',
          kind: kinds.includes(item.kind) ? item.kind : 'grassland',
          priority,
          replaces: families.filter(family => (item.replaces || []).includes(family)),
          envelope,
          description: String(item.description || '').replace(/\s+/g, ' ').trim().slice(0, DESCRIPTION_MAX),
          ...(match === 'climate' ? {} : { match, signature_species: [...new Set(signatures.map(String))] }),
        });
      });
      const free = Array.from({ length: MAX_BIOMES }, (_, index) => `custom_${index + 1}`)
        .filter(id => !taken.has(id));
      rows.forEach((row) => { if (!row.id) row.id = free.shift(); });
      return rows;
    }

    /* ---- sharing codes ------------------------------------------------ */

    const CODE_PREFIX = 'CVXR1';
    const CODE_MAX = 16384;

    function signatureRecords(biomes, species) {
      const authored = new Map((species || []).filter(row => row?.id).map(row => [row.id, row]));
      const selected = new Set();
      const pending = (biomes || []).flatMap(row => row.signature_species || []);
      while (pending.length) {
        const id = pending.pop();
        const row = authored.get(id);
        if (!row || selected.has(id)) continue;
        selected.add(id);
        for (const link of row.links || []) pending.push(link.target);
      }
      return [...authored.values()].filter(row => selected.has(row.id));
    }

    // FNV-1a over the code's text: enough to tell a damaged paste.
    function checksum(text) {
      let hash = 0x811c9dc5;
      for (let index = 0; index < text.length; index += 1) {
        hash ^= text.charCodeAt(index);
        hash = Math.imul(hash, 0x01000193) >>> 0;
      }
      return hash.toString(16).padStart(8, '0');
    }

    function toBase64Url(text) {
      const bytes = new TextEncoder().encode(text);
      let binary = '';
      bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
      return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    }

    function fromBase64Url(token) {
      const padded = token.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (token.length % 4)) % 4);
      const binary = atob(padded);
      return new TextDecoder().decode(Uint8Array.from(binary, char => char.charCodeAt(0)));
    }

    /* A rules file (web/advanced-settings.js rulesDocument) as a code. */
    function encodeCode(document) {
      const token = toBase64Url(JSON.stringify(document));
      const code = `${CODE_PREFIX}.${token}.${checksum(token)}`;
      if (code.length > CODE_MAX) throw new Error(t('These rules are too large for a sharing code. Export them as a file instead.'));
      return code;
    }

    /* The rules file a code holds; an Error that says why when it holds none. */
    function decodeCode(code) {
      const text = String(code || '').trim();
      const match = /^CVXR1\.([A-Za-z0-9_-]+)\.([0-9a-f]{8})$/.exec(text);
      if (!match || text.length > CODE_MAX) {
        throw new Error(t('That is not a complete rules code. Paste the whole code beginning CVXR1.'));
      }
      if (checksum(match[1]) !== match[2]) throw new Error(t('The rules code is damaged or incomplete. Copy it again.'));
      try {
        return JSON.parse(fromBase64Url(match[1]));
      } catch (_error) {
        throw new Error(t('The rules code is damaged or incomplete. Copy it again.'));
      }
    }

    /* ---- the editor ---------------------------------------------------- */

    function createEditor(options = {}) {
      const host = options.host || null;
      const escapeHtml = options.escapeHtml || plainEscape;
      const onChange = options.onChange || (() => {});
      let biomes = normalise(options.biomes || []);
      let coverage = {};
      let open = null;
      let species = options.species || null;

      const choiceList = (rows, chosen) => rows.map(([value, label]) =>
        `<option value="${escapeHtml(value)}"${value === chosen ? ' selected' : ''}>${escapeHtml(t(label, { unit: Units.unit('temperature-c', 'metric') }))}</option>`).join('');
      const kindLabel = kind => t((KINDS.find(row => row[0] === kind) || KINDS[5])[1]);

      function card(biome, index) {
        const share = coverage[biome.id];
        const taken = share === undefined ? ''
          : share > 0 ? t('{share}% of the land', { share: (100 * share).toFixed(share < 0.01 ? 2 : 1) })
            : t('No ground matched it yet');
        const bounds = ENVELOPE.map(([key, label, step]) => {
          const bound = biome.envelope[key] || {};
          return `<div class="custom-biome-bound">
              <span>${escapeHtml(t(label, { unit: Units.unit('temperature-c', 'metric') }))}</span>
              <input type="number" step="${globalThis.AtlasFormatting?.decimalStep(bound.min) ?? step}" data-env="${key}" data-bound="min" value="${bound.min ?? ''}"
                     placeholder="${escapeHtml(t('any'))}" aria-label="${escapeHtml(t('{label}, at least', { label: t(label, { unit: Units.unit('temperature-c', 'metric') }) }))}">
              <input type="number" step="${globalThis.AtlasFormatting?.decimalStep(bound.max) ?? step}" data-env="${key}" data-bound="max" value="${bound.max ?? ''}"
                     placeholder="${escapeHtml(t('any'))}" aria-label="${escapeHtml(t('{label}, at most', { label: t(label, { unit: Units.unit('temperature-c', 'metric') }) }))}">
            </div>`;
        }).join('');
        const replaces = FAMILIES.map(([family, label]) => `<label class="custom-biome-check">
            <input type="checkbox" data-replace="${family}"${biome.replaces.includes(family) ? ' checked' : ''}>
            <span>${escapeHtml(t(label, { unit: Units.unit('temperature-c', 'metric') }))}</span></label>`).join('');
        const picked = biome.signature_species || [];
        const available = species && [
          ...picked.map(id => species.find(row => row.id === id) || { id, name: id, author: true }),
          ...species.filter(row => !picked.includes(row.id)),
        ];
        const signaturePicker = available ? `
            <label class="brief-field"><span>${escapeHtml(t('Where it grows'))}</span>
              <select data-field="match">${choiceList(MATCH, biome.match || 'climate')}</select></label>
            <fieldset class="custom-biome-signatures"${biome.match ? '' : ' hidden'}>
              <legend>${escapeHtml(t('Signature species'))}</legend>
              <p class="side-note">${escapeHtml(t('Every selected species must be able to live on the same ground. The rule uses climate and terrain before custom biomes, without soil fertility, drainage, native realms or ecosystem relationships.'))}</p>
              <label class="brief-field"><span>${escapeHtml(t('Choose one or more land species'))}</span>
                <select multiple size="5" data-field="signatures">${available.map(row =>
                  `<option value="${escapeHtml(row.id)}"${picked.includes(row.id) ? ' selected' : ''}>${
                    escapeHtml(row.author ? row.name : t(row.name))}</option>`).join('')}</select></label>
            </fieldset>` : '';
        return `<details class="custom-biome" data-biome-index="${index}"${open === biome.id ? ' open' : ''}>
          <summary><span class="custom-biome-swatch" style="background:${escapeHtml(biome.colour)}" aria-hidden="true"></span>
            <strong>${escapeHtml(biome.name)}</strong>
            <span class="side-note">${escapeHtml(kindLabel(biome.kind))}${taken ? ` · ${escapeHtml(taken)}` : ''}</span></summary>
          <div class="custom-biome-fields">
            <label class="brief-field"><span>${escapeHtml(t('Name'))}</span>
              <input type="text" data-field="name" maxlength="${NAME_MAX}" value="${escapeHtml(biome.name)}"></label>
            <label class="brief-field"><span>${escapeHtml(t('Colour'))}</span>
              <input type="color" data-field="colour" value="${escapeHtml(biome.colour)}"></label>
            <label class="brief-field"><span>${escapeHtml(t('Map symbol'))}</span>
              <select data-field="symbol">${choiceList(SYMBOLS, biome.symbol)}</select></label>
            <label class="brief-field"><span>${escapeHtml(t('What grows there'))}</span>
              <select data-field="kind">${choiceList(KINDS, biome.kind)}</select></label>
            <label class="brief-field"><span>${escapeHtml(t('Priority (1–9, higher wins)'))}</span>
              <input type="number" min="1" max="9" step="1" data-field="priority" value="${biome.priority}"></label>
            <fieldset class="custom-biome-replaces"><legend>${escapeHtml(t('May replace (none ticked: any land)'))}</legend>${replaces}</fieldset>
            ${signaturePicker}
            <fieldset class="custom-biome-envelope"${biome.match === 'species' ? ' hidden' : ''}><legend>${escapeHtml(t('The climate it grows in (leave blank for any)'))}</legend>
              <div class="custom-biome-bound custom-biome-bound-head"><span></span><span>${escapeHtml(t('At least'))}</span><span>${escapeHtml(t('At most'))}</span></div>
              ${bounds}</fieldset>
            <label class="brief-field"><span>${escapeHtml(t('In your words'))}</span>
              <textarea data-field="description" rows="2" maxlength="${DESCRIPTION_MAX}">${escapeHtml(biome.description)}</textarea></label>
            <button type="button" class="btn btn-ghost btn-sm" data-biome-remove="${index}">${escapeHtml(t('Remove this biome'))}</button>
          </div>
        </details>`;
      }

      function render() {
        if (!host) return;
        const full = biomes.length >= MAX_BIOMES;
        host.innerHTML = `${biomes.length ? biomes.map(card).join('')
          : `<div class="panel-empty"><strong>${escapeHtml(t('No biomes of your own yet'))}</strong>
              <p>${escapeHtml(t('Choose Add a biome, name it and say the climate it grows in: the world draws it wherever that climate holds, over the biomes it grows. A sharing code from someone else, pasted above, brings theirs.'))}</p></div>`}
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Define a biome and choose where it grows." data-biome-add${full ? ' disabled' : ''}>${escapeHtml(t('Add a biome'))}</button>
          <span class="advanced-link-note">${escapeHtml(t('{count} of {max}', { count: biomes.length, max: MAX_BIOMES }))}</span>`;
      }

      // One card's inputs read back into its record.
      function readCard(node, biome) {
        const value = name => node.querySelector?.(`[data-field="${name}"]`)?.value;
        const match = value('match') || biome.match || 'climate';
        const selected = node.querySelector?.('[data-field="signatures"]')?.selectedOptions;
        const envelope = {};
        ENVELOPE.forEach(([key]) => {
          const low = node.querySelector?.(`[data-env="${key}"][data-bound="min"]`)?.value;
          const high = node.querySelector?.(`[data-env="${key}"][data-bound="max"]`)?.value;
          if ((low ?? '') !== '' || (high ?? '') !== '') {
            envelope[key] = { min: (low ?? '') === '' ? null : Number(low), max: (high ?? '') === '' ? null : Number(high) };
          }
        });
        return {
          ...biome,
          name: value('name') || biome.name,
          colour: value('colour') || biome.colour,
          symbol: value('symbol') || biome.symbol,
          kind: value('kind') || biome.kind,
          priority: Number(value('priority') || biome.priority),
          replaces: FAMILIES.map(row => row[0]).filter(family =>
            node.querySelector?.(`[data-replace="${family}"]`)?.checked),
          envelope,
          match,
          signature_species: selected ? Array.from(selected, option => option.value) : biome.signature_species,
          description: value('description') ?? biome.description,
        };
      }

      function changed(event) {
        const node = event.target?.closest?.('[data-biome-index]');
        if (!node) return;
        const index = Number(node.dataset.biomeIndex);
        if (!biomes[index]) return;
        biomes[index] = readCard(node, biomes[index]);
        biomes = normalise(biomes);
        if (event.target.dataset.field === 'match') {
          node.querySelector('.custom-biome-signatures').hidden = !biomes[index].match;
          node.querySelector('.custom-biome-envelope').hidden = biomes[index].match === 'species';
        }
        // The summary follows the name and colour without redrawing the
        // card the author is typing in.
        const summary = node.querySelector?.('summary strong');
        if (summary) summary.textContent = biomes[index]?.name || '';
        const swatch = node.querySelector?.('.custom-biome-swatch');
        if (swatch && biomes[index]) swatch.style.background = biomes[index].colour;
        onChange(get());
      }

      function addBiome(signature) {
        if (biomes.length >= MAX_BIOMES) return false;
        biomes = normalise([...biomes, { name: t('New biome {number}', { number: biomes.length + 1 }),
          colour: DEFAULT_COLOURS[biomes.length % DEFAULT_COLOURS.length],
          ...(signature ? { match: 'species', signature_species: [signature] } : {}) }]);
        open = biomes[biomes.length - 1].id;
        render();
        host?.querySelector?.(`[data-biome-index="${biomes.length - 1}"] input[data-field="name"]`)?.focus();
        onChange(get());
        return true;
      }

      function clicked(event) {
        const add = event.target?.closest?.('[data-biome-add]');
        const remove = event.target?.closest?.('[data-biome-remove]');
        if (add) {
          addBiome();
        } else if (remove) {
          biomes.splice(Number(remove.dataset.biomeRemove), 1);
          biomes = normalise(biomes);
          render();
          onChange(get());
        }
      }

      function toggled(event) {
        const node = event.target?.closest?.('[data-biome-index]');
        if (node && node.open) open = biomes[Number(node.dataset.biomeIndex)]?.id || null;
      }

      if (host?.addEventListener) {
        host.addEventListener('change', changed);
        host.addEventListener('click', clicked);
        host.addEventListener('toggle', toggled, true);
      }

      function get() {
        return biomes.map(biome => ({ ...biome, replaces: [...biome.replaces],
          envelope: JSON.parse(JSON.stringify(biome.envelope)),
          ...(biome.match ? { signature_species: [...biome.signature_species] } : {}) }));
      }

      function set(list, shares = null) {
        biomes = normalise(list);
        coverage = {};
        (shares || []).forEach((row) => { coverage[row.id] = Number(row.land_share) || 0; });
        render();
      }

      function setSpecies(rows) {
        species = rows;
      }

      function dispose() {
        host?.removeEventListener?.('change', changed);
        host?.removeEventListener?.('click', clicked);
        host?.removeEventListener?.('toggle', toggled, true);
      }

      render();
      return Object.freeze({ get, set, setSpecies, addBiome, render, dispose });
    }

    /* ---- a built world's rules, in the Climate Lab ---------------------- */

    function createWorldRules(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || plainEscape;
      const requestConfirmation = context.requestConfirmation || (async () => false);
      const startJob = context.startJob || (() => false);
      // The Climate place's footer reads what is pending from here.
      const onPending = context.onPending || (() => {});
      const el = id => doc.getElementById?.(id) || null;
      const ownedListeners = [];
      let editor = null;
      let saved = null;
      let importedSpecies = [];
      let initialized = false;
      let version = 0;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        ownedListeners.push([target, type, handler]);
      }

      function setStatus(message) {
        const status = el('world-rules-status');
        if (status) status.textContent = message;
      }

      function setShareStatus(message) {
        const status = el('world-rules-share-status');
        if (status) status.textContent = message;
      }

      /* How many edits are waiting in this section: the rule fields that
         differ from the world's own, its biome list, and species a pasted
         code brought. Zero until the rules are open. */
      function pending() {
        if (!saved) return 0;
        let count = 0;
        doc.querySelectorAll?.('[data-world-rule]')?.forEach?.((input) => {
          const before = Number(saved.rules?.[input.dataset.worldRule]);
          const now = input.value === '' ? NaN : Number(input.value);
          if (Number.isFinite(before) && Number.isFinite(now) && now !== before) count += 1;
        });
        const current = normalise(editor ? editor.get() : saved.custom_biomes || []);
        const previous = normalise(saved.custom_biomes || []);
        if (JSON.stringify(current) !== JSON.stringify(previous)) count += 1;
        if (importedSpecies.length) count += 1;
        return count;
      }

      // Each rule as a number field, the world's value in it, Earth's beside.
      function renderRules() {
        const host = el('world-rules-fields');
        if (!host || !saved) return;
        const label = name => saved.labels?.[name] || name.replace(/_/g, ' ');
        host.innerHTML = Object.entries(saved.rules).map(([name, value]) => {
          const [lo, hi] = saved.limits?.[name] || ['', ''];
          return `<label class="world-rule-field"><span>${escapeHtml(t(label(name)))}</span>
            <input type="number" step="0.001" data-world-rule="${escapeHtml(name)}" value="${escapeHtml(String(value))}"
                   min="${lo}" max="${hi}">
            <span class="side-note">${escapeHtml(t('Earth {value}', { value: String(saved.earth?.[name] ?? '') }))}</span></label>`;
        }).join('');
      }

      /* A language switch says the rule labels and the biome editor again.
         The inputs keep the values the author has typed or pasted. */
      function relabel() {
        if (!saved) return;
        const label = name => saved.labels?.[name] || name.replace(/_/g, ' ');
        doc.querySelectorAll?.('[data-world-rule]')?.forEach?.((input) => {
          const row = input.closest?.('.world-rule-field');
          const caption = row?.querySelector?.(':scope > span:not(.side-note)');
          if (caption) caption.textContent = t(label(input.dataset.worldRule));
          const earth = row?.querySelector?.(':scope > .side-note');
          if (earth) {
            earth.textContent = t('Earth {value}', {
              value: String(saved.earth?.[input.dataset.worldRule] ?? '') });
          }
        });
        editor?.render();
        onPending();
      }

      function asked() {
        const rules = {};
        doc.querySelectorAll?.('[data-world-rule]')?.forEach?.((input) => {
          const number = Number(input.value);
          if (input.value !== '' && Number.isFinite(number)) rules[input.dataset.worldRule] = number;
        });
        const biomes = editor ? editor.get() : saved?.custom_biomes || [];
        const species = signatureRecords(biomes, importedSpecies);
        return { rules, custom_biomes: biomes, ...(species.length ? { custom_species: species } : {}) };
      }

      async function load() {
        const worldId = state.activeWorldId;
        if (!worldId || !request) return;
        const mine = ++version;
        setStatus(t('Reading this world’s rules…'));
        try {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/rules`);
          const data = await answer.json();
          if (!answer.ok) throw new Error(data.error || t('the rules could not be read'));
          if (mine !== version || state.activeWorldId !== worldId) return;
          saved = data;
          importedSpecies = [];
          renderRules();
          if (!editor) editor = createEditor({ host: el('world-custom-biomes'), escapeHtml });
          editor.setSpecies(data.signature_species || []);
          editor.set(data.custom_biomes || [], data.coverage || []);
          setStatus('');
          onPending();
        } catch (error) {
          if (mine === version) setStatus(error.message);
        }
      }

      async function newBiome(signature) {
        const worldId = state.activeWorldId;
        if (!saved) await load();
        if (!saved || worldId !== state.activeWorldId) return;
        if (!editor?.addBiome(signature)) {
          setStatus(t('This world already has {max} custom biomes.', { max: MAX_BIOMES }));
          el('world-rules-status')?.scrollIntoView?.({ block: 'nearest' });
        } else {
          onPending();
        }
      }

      async function apply() {
        const worldId = state.activeWorldId;
        if (!saved) await load();
        if (!worldId || !saved || worldId !== state.activeWorldId) return;
        try {
          await rebuild(worldId, asked());
        } catch (error) {
          setStatus(error.message);
        }
      }

      async function rebuild(worldId, body, onComplete) {
        const url = `/api/worlds/${encodeURIComponent(worldId)}/rules-apply`;
        const post = body => request(url, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const answer = await post({ ...body, preview: true });
        const data = await answer.json();
        if (!answer.ok) throw new Error(data.error || t('the rebuild could not be planned'));
        const description = [
          body.wildlife && t('Changing this habitat also changes a custom biome.'),
          data.keeps_terrain
            ? t('The terrain stays exactly as it is. The climate, rivers, biomes, soils and towns are solved again on it, and the world as it is now stays in its history as a restore point.')
            : t('The whole world is simulated again under these rules. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
          globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
            ?? (data.estimate?.text || ''),
        ].filter(Boolean).join(' ');
        if (worldId !== state.activeWorldId || !await requestConfirmation({
          eyebrow: t('Rules of the world'),
          title: t('Rebuild this world under these rules?'),
          description,
          confirmLabel: t('Apply and rebuild'),
        }) || worldId !== state.activeWorldId) return false;
        const started = await post(body);
        const result = await started.json();
        if (!started.ok) throw new Error(result.error || t('the rebuild could not start'));
        setStatus(t('Rebuilding under the new rules.'));
        startJob(worldId, { kind: 'rules', startText: t('Rules of the world changed'),
          subtitle: t('Rules · rebuild'),
          doneText: t('Rebuilt under the new rules. A restore point is in this world’s history.'),
          onComplete: () => {
            if (state.activeWorldId !== worldId) return;
            setStatus('');
            if (saved) load();
            onComplete?.();
          },
          onFailure: job => setStatus(job?.error || t('The rebuild failed. Check the build window for details.')),
          onCancel: () => setStatus(t('The rebuild was cancelled.')) });
        return true;
      }

      /* A refused clipboard leaves the code selected in its field; the
         browser's own English error is not the author's business. */
      async function copyCode(code) {
        try {
          const clipboard = globalThis.navigator?.clipboard;
          if (!clipboard?.writeText) return false;
          await clipboard.writeText(code);
          return true;
        } catch (_error) {
          return false;
        }
      }

      /* The code field waits behind "Use a code…"; it is never in the tab
         order, and never focused, until someone asks for it. */
      function revealCodeRow({ focus = false } = {}) {
        const row = el('world-rules-code-row');
        if (row) row.hidden = false;
        el('btn-world-rules-use-code')?.setAttribute('aria-expanded', 'true');
        if (focus) {
          el('world-rules-code')?.focus?.({ preventScroll: true });
          row?.scrollIntoView?.({ block: 'nearest' });
        }
      }

      /* The world's rules and biomes as a code another copy can paste into
         Create's Rules of the world. */
      async function share() {
        if (!saved) await load();
        const body = asked();
        try {
          const code = encodeCode({ kind: 'cartovox-world-rules', schema: 2, name: state.activeWorldData?.name || '',
            rules: body.rules, biomes: body.custom_biomes,
            custom_species: signatureRecords(body.custom_biomes, [...(saved?.custom_species || []), ...importedSpecies]) });
          const field = el('world-rules-code');
          if (field) field.value = code;
          const copied = await copyCode(code);
          if (!copied) {
            revealCodeRow({ focus: true });
            field?.select?.();
          }
          setShareStatus(copied ? t('The rules code is copied.') : t('Select the code and copy it.'));
        } catch (error) {
          setShareStatus(error.message || t('Select the code and copy it.'));
        }
      }

      async function useCode() {
        try {
          const read = decodeCode(el('world-rules-code')?.value);
          if (!saved) await load();
          doc.querySelectorAll?.('[data-world-rule]')?.forEach?.((input) => {
            const value = read.rules?.[input.dataset.worldRule];
            if (typeof value === 'number' && Number.isFinite(value)) input.value = String(value);
          });
          if (Array.isArray(read.biomes) && editor) {
            const available = saved.signature_species || [];
            const known = new Set(available.map(row => row.id));
            importedSpecies = signatureRecords(read.biomes, Array.isArray(read.custom_species) ? read.custom_species : [])
              .filter(row => !known.has(row.id));
            editor.setSpecies([...available, ...importedSpecies.filter(row => row.domain === 'land')
              .map(row => ({ id: row.id, name: row.name, author: true }))]);
            editor.set(read.biomes);
          }
          setShareStatus(t('The code’s rules are on the panel. Apply them to rebuild the world.'));
          onPending();
        } catch (error) {
          setShareStatus(error.message);
        }
      }

      function init() {
        if (initialized || !el('world-rules')) return;
        initialized = true;
        listen(el('btn-world-rules-load'), 'click', load);
        listen(el('btn-world-rules-apply'), 'click', apply);
        listen(el('btn-world-rules-share'), 'click', share);
        listen(el('btn-world-rules-use-code'), 'click', () => revealCodeRow({ focus: true }));
        listen(el('btn-world-rules-code'), 'click', useCode);
        listen(doc.defaultView, 'atlas:interface-language-changed', relabel);
      }

      function worldChanged() {
        version += 1;
        saved = null;
        importedSpecies = [];
        editor?.set([]);
        const host = el('world-rules-fields');
        if (host) host.innerHTML = '';
        setStatus('');
        setShareStatus('');
        onPending();
      }

      function dispose() {
        while (ownedListeners.length) {
          const [target, type, handler] = ownedListeners.pop();
          target.removeEventListener?.(type, handler);
        }
        editor?.dispose();
        editor = null;
        initialized = false;
      }

      return Object.freeze({ init, load, newBiome, apply, rebuild, share, useCode, worldChanged,
        pending, dispose });
    }

    return { normalise, encodeCode, decodeCode, signatureRecords, createEditor, createWorldRules,
      MAX_BIOMES, KINDS, SYMBOLS, FAMILIES, ENVELOPE };
  }));
