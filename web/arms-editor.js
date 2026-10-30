/* The arms of the realm chosen in the lore editor (world/heraldry.py): see
   them, change them field by field, keep them, or go back to the world's own.

   The editor offers only what heraldry allows. A divided field is one metal
   and one colour and takes no ordinary; a charge on it is counterchanged.
   Every change is drawn by the server, which also says which rule a design
   breaks (a colour on a colour, say) before it can be kept. Kept arms are an
   ordinary lore edit (realms[<id>].arms), so they survive rebuilds and undo
   like any other, and redraw the dossier, the Compendium and the player vault. */
(function attachAtlasArmsEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasArmsEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function armsEditorModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const LABELS = {
    'per pale': 'Per pale', 'per fess': 'Per fess', 'per bend': 'Per bend', 'per bend sinister': 'Per bend sinister',
    'per chevron': 'Per chevron', 'per saltire': 'Per saltire', plain: 'Plain field',
  };
  const titled = value => LABELS[value] || String(value).charAt(0).toUpperCase() + String(value).slice(1);

  /* The design the controls describe, in world/heraldry.py's shape. */
  function specFrom(values) {
    const divided = values.division !== 'plain';
    const spec = {shape: values.shape, field: {division: values.division,
      tinctures: divided ? [values.tincture, values.second] : [values.tincture]}};
    if (!divided && values.ordinary) spec.ordinary = {kind: values.ordinary, line: values.line || 'plain', tincture: values.ordinaryTincture};
    if (values.charge) spec.charge = {kind: values.charge, arrangement: values.arrangement || 'one',
      tincture: divided ? 'counterchanged' : values.chargeTincture};
    return spec;
  }

  function create({document: doc, state, fetch: request, escapeHtml, save}) {
    const node = id => doc.getElementById(id);
    let data = null, current = null, epoch = 0, previewing = 0, mounted = false, valid = false;
    // The world the arms in `data` were read from: the active world may
    // change, or be none, while they are read.
    let dataWorld = null;
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
    const viewBox = () => node('le-arms')?.querySelector('.le-arms-view');

    function options(values, chosen, blank, label = titled) {
      return (blank ? `<option value="">${escapeHtml(blank)}</option>` : '')
        + values.map(value => `<option value="${escapeHtml(value)}"${value === chosen ? ' selected' : ''}>${escapeHtml(label(value))}</option>`).join('');
    }
    function tinctures(chosen) {
      return (data?.options?.tinctures || []).map(row =>
        `<option value="${row.id}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(titled(row.id))}${row.metal ? ' (metal)' : ''}</option>`).join('');
    }
    function status(text) { const line = node('le-arms-status'); if (line) line.textContent = text; }

    function mount() {
      if (mounted) return true;
      const realm = node('le-realm-select')?.closest('.le-group');
      if (!realm) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-arms realm-design';
      group.id = 'le-arms';
      group.innerHTML = `
        <h3 class="realm-design-title" data-i18n="Arms of the chosen realm">Arms of the chosen realm</h3>
        <figure class="le-arms-view realm-design-preview" aria-label="Arms preview" data-i18n-attrs="aria-label">
          <div class="realm-design-art"><img id="le-arms-image" alt=""></div>
          <figcaption>
            <h4 id="le-arms-realm" class="realm-design-name"></h4>
            <p id="le-arms-blazon" class="le-arms-blazon"></p>
            <p id="le-arms-origin" class="side-note" data-keep-note></p>
          </figcaption>
        </figure>
        <div class="le-arms-controls">
          <fieldset class="realm-design-fields">
            <legend data-i18n="Shield &amp; field">Shield &amp; field</legend>
            <label>Shield shape<select id="le-arms-shape" aria-label="Shield" data-i18n-attrs="aria-label"></select></label>
            <label>Field division<select id="le-arms-division" aria-label="Field" data-i18n-attrs="aria-label"></select></label>
            <label>Field tincture<select id="le-arms-tincture" aria-label="Field tincture" data-i18n-attrs="aria-label"></select></label>
            <label>Second tincture<select id="le-arms-second" aria-label="Second tincture" data-i18n-attrs="aria-label"></select></label>
          </fieldset>
          <fieldset class="realm-design-fields">
            <legend data-i18n="Ordinary">Ordinary</legend>
            <label>Ordinary<select id="le-arms-ordinary" aria-label="Ordinary" data-i18n-attrs="aria-label"></select></label>
            <label>Line style<select id="le-arms-line" aria-label="Line of the ordinary" data-i18n-attrs="aria-label"></select></label>
            <label class="realm-design-wide">Ordinary tincture<select id="le-arms-ordinary-tincture" aria-label="Tincture of the ordinary" data-i18n-attrs="aria-label"></select></label>
          </fieldset>
          <fieldset class="realm-design-fields">
            <legend data-i18n="Charge">Charge</legend>
            <label>Charge<select id="le-arms-charge" aria-label="Charge" data-i18n-attrs="aria-label"></select></label>
            <label>Arrangement<select id="le-arms-arrangement" aria-label="How many charges" data-i18n-attrs="aria-label"></select></label>
            <label class="realm-design-wide">Charge tincture<select id="le-arms-charge-tincture" aria-label="Tincture of the charges" data-i18n-attrs="aria-label"></select></label>
          </fieldset>
        </div>
        <div class="realm-design-footer">
          <div class="btn-row realm-design-actions">
            <button type="button" id="le-arms-keep" class="btn btn-primary btn-sm" disabled data-i18n="Keep these arms">Keep these arms</button>
            <button type="button" id="le-arms-world" class="btn btn-ghost btn-sm" disabled data-i18n="Use the world&#x27;s arms">Use the world's arms</button>
          </div>
          <p id="le-arms-status" class="side-note realm-design-status" role="status"></p>
        </div>`;
      realm.after(group);
      group.addEventListener('change', event => { if (event.target.tagName === 'SELECT') changed(); });
      node('le-realm-select').addEventListener('change', show);
      node('le-arms-keep').addEventListener('click', keep);
      node('le-arms-world').addEventListener('click', useWorlds);
      // The lore editor rewrites the realm list whenever the world's lore is
      // read again: the arms follow.
      new MutationObserver(() => load()).observe(node('le-realm-select'), {childList: true});
      return true;
    }

    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (data?.realms || []).find(row => row.id === value || row.name === value) || null;
    };

    function fill(spec) {
      const o = data.options;
      node('le-arms-shape').innerHTML = options(o.shapes, spec.shape);
      node('le-arms-division').innerHTML = options(o.divisions, spec.field.division);
      node('le-arms-tincture').innerHTML = tinctures(spec.field.tinctures[0]);
      node('le-arms-second').innerHTML = tinctures(spec.field.tinctures[1] || (o.tinctures.find(row => row.metal !== o.tinctures.find(t => t.id === spec.field.tinctures[0])?.metal)?.id));
      node('le-arms-ordinary').innerHTML = options(o.ordinaries, spec.ordinary?.kind, 'No ordinary');
      node('le-arms-line').innerHTML = options(o.lines, spec.ordinary?.line || 'plain', '',
        line => (line === 'plain' ? 'Straight line' : `${titled(line)} line`));
      node('le-arms-ordinary-tincture').innerHTML = tinctures(spec.ordinary?.tincture || 'argent');
      node('le-arms-charge').innerHTML = options(o.charges, spec.charge?.kind, 'No charge');
      node('le-arms-arrangement').innerHTML = options(o.arrangements, spec.charge?.arrangement || 'one');
      node('le-arms-charge-tincture').innerHTML = tinctures(spec.charge && spec.charge.tincture !== 'counterchanged' ? spec.charge.tincture : 'or');
      enable();
    }

    function values() {
      return {shape: node('le-arms-shape').value, division: node('le-arms-division').value,
        tincture: node('le-arms-tincture').value, second: node('le-arms-second').value,
        ordinary: node('le-arms-ordinary').value, line: node('le-arms-line').value,
        ordinaryTincture: node('le-arms-ordinary-tincture').value, charge: node('le-arms-charge').value,
        arrangement: node('le-arms-arrangement').value, chargeTincture: node('le-arms-charge-tincture').value};
    }

    /* Only the controls the chosen field can use. */
    function enable() {
      const v = values(), divided = v.division !== 'plain';
      node('le-arms-second').disabled = !divided;
      node('le-arms-ordinary').disabled = divided;
      node('le-arms-line').disabled = divided || !v.ordinary;
      node('le-arms-ordinary-tincture').disabled = divided || !v.ordinary;
      node('le-arms-arrangement').disabled = !v.charge;
      node('le-arms-charge-tincture').disabled = divided || !v.charge;
      node('le-arms-charge-tincture').title = divided ? 'A charge on a divided field is counterchanged' : '';
    }

    function show() {
      current = chosen();
      const image = node('le-arms-image');
      if (!current) {
        node('le-arms-realm').textContent = '';
        image.removeAttribute('src');
        node('le-arms-blazon').textContent = data ? 'Choose a realm above.' : '';
        node('le-arms-origin').textContent = '';
        node('le-arms-keep').disabled = node('le-arms-world').disabled = true;
        return;
      }
      image.src = `/api/worlds/${encodeURIComponent(dataWorld)}/file/${current.path}?v=${encodeURIComponent(current.blazon)}`;
      image.alt = `Arms of ${current.name}`;
      node('le-arms-realm').textContent = current.name;
      node('le-arms-blazon').textContent = current.blazon;
      node('le-arms-origin').textContent = current.authored ? 'Your arms for this realm.' : 'Drawn from the realm\'s colour, land and rule.';
      fill(current.spec);
      valid = true;
      node('le-arms-keep').disabled = true;
      node('le-arms-world').disabled = !current.authored;
      status('');
    }

    async function load() {
      if (!mount() || !state.activeWorldId) return;
      const version = ++epoch, worldId = state.activeWorldId;
      try {
        // The previous arms stay in view, dimmed, while the next are read.
        const { response, value } = await trackWork(async () => {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/arms`);
          return { response: answer, value: await answer.json() };
        }, { region: viewBox(), notice: false });
        if (!response.ok) throw Error(value.error || 'The arms could not be read');
        if (version !== epoch || worldId !== state.activeWorldId) return;
        data = value;
        dataWorld = worldId;
        show();
      } catch (error) { if (version === epoch) status(error.message); }
    }

    async function changed() {
      enable();
      if (!current) return;
      const spec = specFrom(values()), version = ++previewing;
      status('Drawing…');
      try {
        const { response, value } = await trackWork(async () => {
          const answer = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/arms/preview`, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({spec})});
          return { response: answer, value: await answer.json() };
        }, { region: viewBox(), notice: false });
        if (version !== previewing) return;
        if (!response.ok) throw Error(value.error || 'These arms could not be drawn');
        if (!value.valid) { valid = false; node('le-arms-keep').disabled = true; status(value.reason); return; }
        valid = true;
        node('le-arms-image').src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(value.svg);
        node('le-arms-blazon').textContent = value.blazon;
        node('le-arms-keep').disabled = false;
        status('Not kept yet: Keep these arms to make them the realm\'s.');
      } catch (error) { status(error.message); }
    }

    async function keep() {
      if (!current || !valid) return;
      const spec = specFrom(values());
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.realms = state.loreOverrides.realms || {};
      state.loreOverrides.realms[current.id] = {...(state.loreOverrides.realms[current.id] || {}), arms: spec};
      const name = current.name;
      // The lore save reapplies the world's lore, so the button says it is
      // working until the redrawn arms are back.
      const kept = await trackWork(() => save(`the arms of ${name}`), {
        control: node('le-arms-keep'), working: 'Keeping…',
        notice: { title: 'Still keeping the arms',
                  detail: 'The realm\'s lore is being reapplied; the dossier and Compendium redraw when it finishes.' },
      });
      node('le-arms-keep').disabled = true;
      if (kept) { await load(); status(`Kept as the arms of ${name}.`); }
    }

    async function useWorlds() {
      if (!current) return;
      const record = {...(state.loreOverrides?.realms?.[current.id] || {})};
      delete record.arms;
      state.loreOverrides.realms[current.id] = record;
      const name = current.name;
      const restored = await trackWork(() => save(`going back to the world's arms for ${name}`), {
        control: node('le-arms-world'), working: 'Restoring…',
        notice: { title: 'Still restoring the world\'s arms',
                  detail: 'The realm\'s lore is being reapplied; the dossier and Compendium redraw when it finishes.' },
      });
      if (restored) { await load(); status(`${name} bears the world's arms again.`); }
    }

    return Object.freeze({load, mount});
  }

  return {create, specFrom};
}));
