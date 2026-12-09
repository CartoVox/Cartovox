/* Edit a saved world's Create choices without taking over a new-world draft. */
(() => {
  'use strict';
  const t = (key, values = {}) => window.AtlasInterfaceLanguage.t(key, values);
  const node = (tag, words) => {
    const el = document.createElement(tag);
    if (words) el.textContent = words;
    return el;
  };
  function button(label, primary = false) {
    const el = node('button', t(label));
    el.className = primary ? 'btn btn-primary' : 'btn btn-ghost';
    el.type = 'button';
    return el;
  }
  function sheet(title) {
    const dialog = node('dialog');
    dialog.className = 'flat-world-dialog world-setup-dialog';
    dialog.setAttribute('aria-label', title);
    dialog.append(node('h2', title));
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), {once: true});
    return dialog;
  }
  async function request(id, body) {
    const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/world-setup`, {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(window.AtlasInterfaceLanguage.say(result.i18n?.error, result.error));
    return result;
  }

  async function review(id, source, input) {
    const body = {...input, kind: source.kind, revision: source.revision};
    const preview = await request(id, {...body, preview: true});
    const dialog = sheet(t('Edit world setup') + ' · ' + source.name);
    const impact = {
      keep: 'These changes keep the land and coastline.',
      rim: 'These changes rebuild the rim of the ring. Land and water near the walls can change.',
      regenerate: 'These changes regenerate the terrain. Coasts, rivers and settlements may move.',
    };
    dialog.append(node('p', t(preview.changed ? impact[preview.terrain] : 'No settings have changed.')));
    if (preview.changed) dialog.append(node('p', t('This rebuilds the same world. Names and notes follow surviving places. Names and notes for lost places go to the name review.')));
    const footer = node('footer');
    const back = button('Back');
    back.onclick = () => dialog.close();
    footer.append(back);
    if (preview.changed) {
      const apply = button('Apply', true);
      apply.onclick = () => dialog.close('apply');
      footer.append(apply);
    }
    dialog.append(footer);
    const decision = new Promise(resolve => dialog.addEventListener('close',
      () => resolve(dialog.returnValue === 'apply'), {once: true}));
    dialog.showModal();
    if (!await decision) return false;
    const result = await request(id, body);
    if (!result.world_id) return false;
    window.AtlasEditorBridge.attachJob(id, {kind: 'edit', subtitle: source.name, startText: t('Edit world setup'),
      onComplete: () => window.AtlasEditorBridge.reloadWorld(id)});
    return true;
  }

  // Keep the Create controls and their label/description associations local to
  // this form. The user may already have a different world on the Create sheet.
  function localControls(form) {
    const ids = new Map();
    for (const field of form.querySelectorAll('[id]')) {
      ids.set(field.id, field);
      field.id = 'setup-' + field.id;
    }
    for (const attr of ['for', 'aria-describedby', 'aria-labelledby', 'aria-controls']) {
      for (const el of form.querySelectorAll('[' + attr + ']')) {
        const refs = el.getAttribute(attr).split(/\s+/).map(id => ids.get(id)?.id).filter(Boolean);
        if (refs.length) el.setAttribute(attr, refs.join(' '));
        else el.removeAttribute(attr);
      }
    }
    return {getElementById: id => ids.get(id) || null,
      querySelectorAll: selector => form.querySelectorAll(selector.replace(/#([\w-]+)/g, '#setup-$1')),
      createElement: tag => document.createElement(tag)};
  }

  function choice(form, label, rows, selected) {
    const wrapper = node('label', t(label));
    const menu = node('select');
    for (const row of rows) menu.add(new Option(t(row.name), row.id));
    menu.value = selected;
    wrapper.append(menu);
    form.append(wrapper);
    return menu;
  }

  function planetForm(form, source) {
    const api = window.AtlasWorldBrief;
    const profile = choice(form, 'Planet type', source.planets, source.planet_profile || 'earthlike');
    const land = choice(form, 'Shape of the land', source.presets, source.brief.topology.archetype);
    const paths = {...api.CONTROL_FIELDS, 'brief-thesis': ['thesis'],
      'brief-must-have': ['must_have'], 'brief-prefer': ['prefer'], 'brief-avoid': ['avoid']};
    for (const section of document.querySelectorAll('#create-stage-describe section.brief-section')) {
      const group = node('details');
      group.append(node('summary', section.querySelector('h2')?.textContent || ''));
      group.open = section.id === 'brief-section-planet';
      for (const field of section.querySelectorAll('select, textarea, input')) {
        if (!paths[field.id]) continue;
        const label = field.labels?.[0];
        if (!label) continue;
        const copy = node('label');
        copy.append(node('span', label.querySelector('span, strong')?.textContent || label.textContent.trim()),
          field.cloneNode(true));
        group.append(copy);
      }
      if (group.children.length > 1) form.append(group);
    }
    const doc = localControls(form);
    const state = {activeBrief: structuredClone(source.brief), activePreset: land.value};
    const brief = api.create({document: doc, state});
    brief.fill(state.activeBrief);
    // Only edited controls write back: a saved family, custom land band, or
    // placed region the sheet didn't touch remains exactly as authored.
    const touched = new Set();
    form.addEventListener('input', event => {
      touched.add(event.target.id.replace(/^setup-/, ''));
      brief.syncFamilyRange();
    });
    return () => {
      state.activePreset = land.value;
      const edited = brief.collect(touched.has('brief-land') ? 'brief-land' : undefined);
      const kept = structuredClone(source.brief);
      kept.topology.archetype = land.value;
      for (const id of touched) {
        for (const path of paths[id] || []) {
          const [group, key] = path.split('.');
          if (key) kept[group][key] = edited[group][key];
          else kept[group] = edited[group];
        }
      }
      return {brief: kept, planet_profile: profile.value};
    };
  }

  function discForm(form, source) {
    const record = source.record;
    const panel = document.querySelector('#create-region .create-region-columns').cloneNode(true);
    panel.id = 'create-region';
    panel.dataset.regionShape = 'disc';
    const words = panel.querySelector('.region-brief');
    for (const el of panel.querySelectorAll('.region-only, button, .disc-preview, .region-level-note, #disc-climate-note')) el.remove();
    const main = panel.querySelector('.create-region-main');
    if (words && !main.contains(words)) main.append(words);
    panel.replaceChildren(main);
    // A cloned select may have been used in a new-world draft. Start the
    // saved sheet from its markup defaults, then fill it from the record.
    form.append(panel);
    form.reset();
    const doc = localControls(form);
    const region = window.AtlasRegionCreate.create(doc, window);
    region.fillSetup({...record, disc: {...record.disc, size: record.disc.preset}});
    const seed = doc.getElementById('disc-seed');
    seed.value = source.seed;
    seed.readOnly = true;
    const orbit = doc.getElementById('region-orbit');
    orbit?.addEventListener('toggle', () => { if (orbit.open) region.loadOrbit(); });
    if (orbit?.open) region.loadOrbit();
    if (!record.disc.preset) {
      const custom = node('label', String(record.disc.diameter_km) + ' ' + t('km'));
      const radio = node('input');
      Object.assign(radio, {type: 'radio', name: 'disc-size', value: 'saved', checked: true});
      custom.prepend(radio);
      doc.getElementById('disc-size-options').append(custom);
    }
    form.addEventListener('change', event => {
      region.syncDiscSun();
      if (event.target.dataset.regionChoice === 'planet' && orbit?.open) region.loadOrbit();
    });
    return () => {
      const body = region.inputs();
      if (body.disc.size === 'saved') {
        body.disc.diameter_km = record.disc.diameter_km;
        delete body.disc.size;
      }
      return body;
    };
  }

  async function open(id) {
    const source = await request(id, {read: true});
    const apply = input => review(id, source, input);
    const workshop = {ringworld: window.AtlasRingworldCreate, torus: window.AtlasTorusCreate,
      flat: window.AtlasFlatWorldCreate.instance}[source.kind];
    if (workshop) {
      workshop.open({...source, edit: {name: source.name, apply}});
      return;
    }
    const dialog = sheet(t('Edit world setup') + ' · ' + source.name);
    const form = node('form');
    dialog.append(form);
    const read = source.kind === 'disc' ? discForm(form, source) : planetForm(form, source);
    const status = node('p');
    status.setAttribute('role', 'status');
    const close = button('Cancel');
    close.onclick = () => dialog.close();
    const submit = button('Review changes', true);
    submit.type = 'submit';
    const foot = node('footer');
    foot.append(close, submit);
    form.append(status, foot);
    form.onsubmit = async event => {
      event.preventDefault();
      if (submit.disabled) return;
      submit.disabled = true;
      try {
        if (await apply(read())) dialog.close();
      } catch (error) {
        status.textContent = error.message;
      } finally {
        submit.disabled = false;
      }
    };
    dialog.showModal();
  }
  window.AtlasWorldSetup = {open};
})();
