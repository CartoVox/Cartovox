/* The Props Studio (world/props_studio.py): in-world printables made from
   the saved world -- a town's broadsheet, a royal charter, treaty or
   warrant, a wanted poster, a naturalist's field plate, a GM screen and
   paper standees -- on A4 or Letter.

   Opened from Play's Player exports, from Export › In-world props, and
   from a settlement's or a character's dossier with that place or person
   already chosen. The dialog is built here on first use; a preview is a
   small PNG of the first page, and nothing the studio prints is saved in
   the world. */
(function attachAtlasPropsStudio(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPropsStudio = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function propsStudioModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const KINDS = Object.freeze([
    ['broadsheet', 'Town broadsheet'],
    ['decree', 'Charter, treaty or warrant'],
    ['wanted', 'Wanted poster'],
    ['field_plate', 'Field plate'],
    ['gm_screen', 'GM screen'],
    ['standees', 'Paper standees'],
    ['letter', 'Personal letter'], ['diary', 'Diary page'],
    ['manifest', 'Ship’s manifest'], ['fragment', 'Map fragment'],
  ]);
  const BLURBS = Object.freeze({
    letter: 'Print a letter in a character’s own words, signed in their hand.',
    diary: 'Print a diary entry using a character’s recorded speech or your own text.',
    manifest: 'Print a port’s cargo ledger with its goods, origins and routes.',
    fragment: 'Cut a marked fragment from the map around a place.',
    broadsheet: 'A town’s paper: its news, the weather where it stands, its market’s prices in the realm’s coins, the goods brought in and what folk are saying.',
    decree: 'A royal charter for a town, a treaty between two realms or a warrant for a character, under the ruler’s name, signed in the realm’s script and sealed with its arms.',
    wanted: 'A poster for a character page or a bestiary creature, with the bounty in the realm’s coins and the town where they were last seen.',
    field_plate: 'A naturalist’s plate for a creature or a species: a space to draw it, its range on the world and the climate it keeps to.',
    gm_screen: 'Three or four panels to stand before the game master: the calendar, days of travel between nearby towns, coins and prices, weather and encounter tables and a map strip.',
    standees: 'Characters, creatures and realm banners on cut-and-fold strips, front and back, with base tabs.',
  });
  // Which fields each kind asks for.
  const FIELDS = Object.freeze({
    letter: ['place', 'subject', 'script'], diary: ['place', 'subject', 'script'],
    manifest: ['place'], fragment: ['place'],
    broadsheet: ['place'],
    decree: ['decree', 'place', 'realm', 'other', 'subject', 'script'],
    wanted: ['subject', 'place'],
    field_plate: ['subject', 'scope'],
    gm_screen: ['place', 'panels'],
    standees: ['sets'],
  });
  const SINGLE = new Set(['broadsheet', 'decree', 'wanted', 'field_plate', 'letter', 'diary', 'fragment']);

  let host = null;
  let state = null;
  let preview = null;

  function el(doc, tag, props = {}, children = []) {
    const node = doc.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key === 'text') node.textContent = value;
      else if (key === 'className') node.className = value;
      else if (key in node && key !== 'list') node[key] = value;
      else node.setAttribute(key, value);
    }
    node.append(...children);
    return node;
  }

  function options(doc, select, rows, blank = '') {
    select.replaceChildren();
    if (blank) select.append(el(doc, 'option', { value: '', text: blank }));
    for (const [value, label] of rows) select.append(el(doc, 'option', { value, text: label }));
  }

  function groups(doc, select, sets) {
    select.replaceChildren();
    for (const [label, rows] of sets) {
      if (!rows.length) continue;
      const group = el(doc, 'optgroup', { label });
      for (const [value, text] of rows) group.append(el(doc, 'option', { value, text }));
      select.append(group);
    }
  }

  function field(doc, key, label, control) {
    return el(doc, 'label', { className: 'props-studio-field', 'data-props-field': key }, [
      el(doc, 'span', { text: label }), control]);
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = el(doc, 'dialog', { id: 'props-studio', className: 'props-studio', 'aria-labelledby': 'props-studio-title' });
    const close = el(doc, 'button', { type: 'button', className: 'close-modal', text: '×',
      'data-panel-close': '', 'aria-label': t('Close Props Studio') });
    const head = el(doc, 'div', { className: 'modal-head' }, [
      el(doc, 'div', {}, [el(doc, 'span', { className: 'eyebrow', text: t('Play') }),
        el(doc, 'h2', { id: 'props-studio-title', text: t('Props Studio') })]), close]);
    const kind = el(doc, 'select', { id: 'props-studio-kind' });
    options(doc, kind, KINDS.map(([value, label]) => [value, t(label)]));
    const decree = el(doc, 'select', { id: 'props-studio-decree' });
    options(doc, decree, [['charter', t('Royal charter for a town')], ['treaty', t('Treaty between two realms')],
      ['warrant', t('Warrant for a character')]]);
    const place = el(doc, 'select', { id: 'props-studio-place' });
    const realm = el(doc, 'select', { id: 'props-studio-realm' });
    const other = el(doc, 'select', { id: 'props-studio-other' });
    const subject = el(doc, 'select', { id: 'props-studio-subject' });
    const panels = el(doc, 'select', { id: 'props-studio-panels' });
    options(doc, panels, [['4', t('Four panels')], ['3', t('Three panels')]]);
    const look = el(doc, 'select', { id: 'props-studio-look' });
    options(doc, look, [['parchment', t('Old parchment')], ['woodblock', t('Woodblock print')], ['clean', t('Clean paper')]]);
    const paper = el(doc, 'select', { id: 'props-studio-paper' });
    options(doc, paper, [['a4', 'A4'], ['letter', t('Letter')]]);
    const font = el(doc, 'select', { id: 'props-studio-font' });
    const format = el(doc, 'select', { id: 'props-studio-format' });
    options(doc, format, [['png', 'PNG'], ['pdf', 'PDF']]);
    const seed = el(doc, 'input', { id: 'props-studio-seed', type: 'number', min: '1', max: '9999', value: '1' });
    const note = el(doc, 'textarea', { id: 'props-studio-note', rows: '2', maxLength: 400,
      placeholder: t('A notice, the terms or the crime, in your own words') });
    const check = (id, label, checked) => {
      const input = el(doc, 'input', { id, type: 'checkbox' });
      input.checked = checked;
      return el(doc, 'label', { className: 'props-studio-check', 'data-props-check': id }, [input, el(doc, 'span', { text: label })]);
    };
    const sets = el(doc, 'div', { className: 'props-studio-sets', 'data-props-field': 'sets' }, [
      check('props-studio-characters', t('Characters'), true),
      check('props-studio-creatures', t('Creatures'), true),
      check('props-studio-banners', t('Realm banners'), true),
      check('props-studio-met', t('Only characters the party has met'), false),
    ]);
    const script = check('props-studio-script', t('Sign in the realm’s script'), true);
    script.dataset.propsField = 'script';
    const fields = el(doc, 'div', { className: 'props-studio-fields' }, [
      field(doc, 'kind', t('Make'), kind),
      field(doc, 'decree', t('Document'), decree),
      field(doc, 'place', t('Town'), place),
      field(doc, 'realm', t('Issued by'), realm),
      field(doc, 'other', t('With'), other),
      field(doc, 'scope', t('Map scope'), el(doc, 'select', { id: 'props-studio-scope' })),
      field(doc, 'subject', t('Subject'), subject),
      field(doc, 'panels', t('Panels'), panels),
      sets,
      field(doc, 'look', t('Look'), look),
      field(doc, 'paper', t('Paper'), paper),
      field(doc, 'font', t('Heading font'), font),
      field(doc, 'format', t('File'), format),
      field(doc, 'seed', t('Variation'), seed),
      script,
      field(doc, 'note', t('Your words'), note),
    ]);
    const blurb = el(doc, 'p', { id: 'props-studio-blurb', className: 'side-note' });
    const picture = el(doc, 'img', { id: 'props-studio-preview', alt: t('Preview of the first page') });
    picture.hidden = true;
    // Until a preview is drawn the figure says what will appear there,
    // rather than standing as an empty box beside the choices.
    const waiting = el(doc, 'figcaption', { id: 'props-studio-waiting', className: 'props-studio-waiting',
      text: t('Press Preview to see the first page here.') });
    const figure = el(doc, 'figure', { className: 'props-studio-figure' }, [picture, waiting]);
    const body = el(doc, 'div', { className: 'modal-body props-studio-body' }, [blurb, fields, figure]);
    const show = el(doc, 'button', { type: 'button', id: 'props-studio-show', className: 'btn btn-ghost btn-sm', text: t('Preview') });
    const tokenBtn = el(doc, 'button', { type: 'button', id: 'props-studio-token', className: 'btn btn-ghost btn-sm', text: t('Token & medallion') });
    const download = el(doc, 'button', { type: 'button', id: 'props-studio-download', className: 'btn btn-primary btn-sm', text: t('Download') });
    const status = el(doc, 'p', { id: 'props-studio-status', role: 'status', 'aria-live': 'polite' });
    const foot = el(doc, 'div', { className: 'modal-foot props-studio-foot' }, [show, tokenBtn, download, status]);
    host.append(head, body, foot);
    (doc.getElementById?.('app') || doc.body).append(host);
    close.addEventListener('click', () => host.close());
    // A preview of another kind is put away when the kind changes.
    const changed = () => {
      picture.hidden = true;
      waiting.hidden = false;
      arrange();
    };
    kind.addEventListener('change', changed);
    decree.addEventListener('change', changed);
    show.addEventListener('click', () => run(true));
    tokenBtn.addEventListener('click', () => {
      if (!globalThis.AtlasTokenComposer) return;
      const chosen = query(false);
      const subject = node('props-studio-subject');
      const [kind, ...id] = (chosen.get('subject') || '').split(':');
      if (kind === 'character' || kind === 'creature') {
        globalThis.AtlasTokenComposer.open({ worldId: state.worldId, subjectKind: kind,
          subjectKey: id.join(':'), subjectName: subject.selectedOptions[0].textContent });
        return;
      }
      const town = state.data?.places?.find(row => row.id === chosen.get('place'));
      const realms = state.data?.realms || [];
      const realm = realms.find(row => row.id === chosen.get('realm')) || realms.find(row => row.name === town?.realm);
      globalThis.AtlasTokenComposer.open({ worldId: state.worldId, subjectKind: 'realm',
        subjectKey: realm?.id, subjectName: realm?.name || town?.realm || '' });
    });
    download.addEventListener('click', () => run(false));
    host.addEventListener('close', () => {
      if (preview) globalThis.URL?.revokeObjectURL?.(preview);
      preview = null;
    });
    return host;
  }

  function node(id) { return host?.querySelector?.(`#${id}`); }

  /* The fields the chosen kind asks for, and its subjects. */
  function arrange() {
    const doc = host.ownerDocument;
    const kind = node('props-studio-kind').value;
    const decree = node('props-studio-decree').value;
    const wanted = new Set(FIELDS[kind]);
    if (kind === 'decree') {
      if (decree !== 'treaty') wanted.delete('other');
      if (decree !== 'warrant') wanted.delete('subject');
    }
    if (SINGLE.has(kind)) wanted.add('format');
    if (kind !== 'standees') wanted.add('note');
    for (const row of host.querySelectorAll('[data-props-field]')) {
      const key = row.dataset.propsField;
      const always = ['kind', 'look', 'paper', 'seed'].includes(key) || (key === 'font' && state?.data?.fonts?.length);
      row.hidden = !(always || wanted.has(key));
    }
    node('props-studio-blurb').textContent = t(BLURBS[kind]);
    const data = state?.data || {};
    const personal = ['decree', 'letter', 'diary'].includes(kind);
    const place = node('props-studio-place');
    const placeId = place.value;
    const choices = kind === 'manifest' ? data.ports || [] : data.places || [];
    options(doc, place, choices.map(row => [row.id, row.realm ? `${row.name} · ${row.realm}` : row.name]));
    if (choices.some(row => row.id === placeId)) place.value = placeId;
    const subject = node('props-studio-subject');
    // A dossier's person or creature first, once; then the author's choice.
    const keep = state?.subject || subject.value || '';
    if (state) state.subject = '';
    const people = (data.characters || []).map(row => [`character:${row.id}`, row.name]);
    const beasts = (data.creatures || []).map(row => [`creature:${row.id}`, row.name]);
    if (kind === 'field_plate') {
      groups(doc, subject, [[t('Creatures'), beasts], [t('Species'), (data.species || []).map(row => [`species:${row.id}`, row.name])]]);
    } else if (personal) {
      groups(doc, subject, [[t('Characters'), people]]);
    } else {
      groups(doc, subject, [[t('Characters'), people], [t('Creatures'), beasts]]);
    }
    if ([...subject.options].some(option => option.value === keep)) subject.value = keep;
    // A poster or warrant needs someone to name. With no character page or
    // creature to choose, the empty picker says so and the prop waits,
    // rather than printing a refusal after Preview is pressed.
    const nobody = wanted.has('subject') && !subject.options.length;
    if (nobody) {
      subject.append(el(doc, 'option', { value: '', text: personal
        ? t('No character pages have been written yet.') : t('No character pages or bestiary creatures yet') }));
    }
    subject.disabled = nobody;
    if (state?.data) {
      for (const id of ['props-studio-show', 'props-studio-download']) node(id).disabled = nobody || (kind === 'manifest' && !choices.length);
      node('props-studio-status').textContent = kind === 'manifest' && !choices.length ? t('No trading ports in this world.') : !nobody ? '' : personal
        ? t('No character pages have been written yet.')
        : t('Write a character page or add a bestiary creature in the Compendium first.');
    }
    const met = host.querySelector('[data-props-check="props-studio-met"]');
    if (met) met.hidden = !data.campaign;
    const script = node('props-studio-script');
    script.disabled = !data.script;
    if (!data.script) script.checked = false;
  }

  function query(preview) {
    const value = id => node(id)?.value ?? '';
    const flag = id => (node(id)?.checked ? '1' : '0');
    const kind = value('props-studio-kind');
    const values = { kind, lang: globalThis.__atlasInterfaceLanguage?.language?.() || 'en', paper: value('props-studio-paper'), look: value('props-studio-look'),
      seed: value('props-studio-seed') || '1', format: SINGLE.has(kind) ? value('props-studio-format') : 'pdf' };
    const wanted = new Set([...host.querySelectorAll('[data-props-field]')].filter(row => !row.hidden)
      .map(row => row.dataset.propsField));
    if (wanted.has('decree')) values.decree = value('props-studio-decree');
    for (const key of ['place', 'realm', 'other', 'subject', 'scope', 'panels', 'font', 'note']) {
      if (wanted.has(key) && value(`props-studio-${key}`)) values[key] = value(`props-studio-${key}`);
    }
    if (wanted.has('script')) values.script = flag('props-studio-script');
    if (wanted.has('sets')) {
      for (const key of ['characters', 'creatures', 'banners', 'met']) values[key] = flag(`props-studio-${key}`);
    }
    if (state?.data?.campaign) values.campaign = state.data.campaign.id;
    if (preview) values.preview = '1';
    return new URLSearchParams(values);
  }

  function fileName(params) {
    const kind = params.get('kind');
    const stem = { broadsheet: 'broadsheet', decree: params.get('decree') || 'charter', wanted: 'wanted-poster',
      field_plate: 'field-plate', gm_screen: `gm-screen-${params.get('panels') || '4'}-panel`, standees: 'standees',
      letter: 'letter', diary: 'diary', manifest: 'ships-manifest', fragment: 'map-fragment' }[kind];
    return `${stem}-${params.get('paper')}.${params.get('format')}`;
  }

  async function run(asPreview) {
    if (!state) return;
    const params = query(asPreview);
    const status = node('props-studio-status');
    const control = node(asPreview ? 'props-studio-show' : 'props-studio-download');
    status.textContent = asPreview ? t('Drawing a preview…') : t('Printing…');
    control.disabled = true;
    try {
      const response = await state.fetch(`/api/worlds/${encodeURIComponent(state.worldId)}/props?${params}`);
      if (!response.ok || response.headers?.get?.('content-type')?.includes('application/json')) {
        let message = t('The prop could not be printed.');
        try {
          const body = await response.json();
          message = globalThis.AtlasHelpers?.notOnFlatWorld(body) || body.error || message;
        } catch (_) { /* not JSON */ }
        throw new Error(message);
      }
      const blob = await response.blob();
      const href = globalThis.URL.createObjectURL(blob);
      if (asPreview) {
        if (preview) globalThis.URL.revokeObjectURL?.(preview);
        preview = href;
        const picture = node('props-studio-preview');
        picture.src = href;
        picture.hidden = false;
        node('props-studio-waiting').hidden = true;
        status.textContent = t('Preview of the first page.');
      } else {
        try {
          const link = host.ownerDocument.createElement('a');
          link.href = href;
          link.download = fileName(params);
          link.click?.();
        } finally { globalThis.URL.revokeObjectURL?.(href); }
        status.textContent = t('Downloaded.');
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      control.disabled = false;
    }
  }

  /* Opens the studio: { document, worldId, fetch?, kind?, place?, realm?,
     subject? } -- a dossier passes its place or person. */
  async function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId) return null;
    build(doc);
    state = { worldId: String(options.worldId), fetch: options.fetch || ((...args) => globalThis.fetch(...args)),
      subject: options.subject || '', data: null };
    const kind = node('props-studio-kind');
    if (options.kind && KINDS.some(([value]) => value === options.kind)) kind.value = options.kind;
    const picture = node('props-studio-preview');
    picture.hidden = true;
    picture.removeAttribute('src');
    node('props-studio-waiting').hidden = false;
    const status = node('props-studio-status');
    status.textContent = t('Reading the world…');
    for (const id of ['props-studio-show', 'props-studio-download']) node(id).disabled = true;
    if (!host.open) host.showModal?.();
    const worldId = state.worldId;
    try {
      const response = await state.fetch(`/api/worlds/${encodeURIComponent(worldId)}/props?options=1`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || t('The prop could not be printed.'));
      if (state.worldId !== worldId) return host;
      state.data = data;
      options_(doc, data, options);
      arrange();
    } catch (error) {
      status.textContent = error.message;
    }
    return host;
  }

  function options_(doc, data, chosen) {
    const sheets = globalThis.AtlasInterfaceLanguage?.sayAll?.(data.sheets || []) || data.sheets || [];
    options(doc, node('props-studio-scope'), sheets.map(row => [row.key, row.title]), t('World map'));
    if (sheets.some(row => row.key === chosen.scope)) node('props-studio-scope').value = chosen.scope;
    const realms = (data.realms || []).map(row => [row.id, row.name]);
    options(doc, node('props-studio-place'), (data.places || []).map(row => [row.id,
      row.realm ? `${row.name} · ${row.realm}` : row.name]));
    options(doc, node('props-studio-realm'), realms, t('The town’s realm'));
    options(doc, node('props-studio-other'), realms, t('A neighbouring realm'));
    options(doc, node('props-studio-font'), (data.fonts || []).map(row => [row.id, row.name]), t('Built-in'));
    const place = String(chosen.place || '').replace(/^cities:/, '');
    if (place && (data.places || []).some(row => row.id === place)) node('props-studio-place').value = place;
    if (chosen.realm && realms.some(([id]) => id === chosen.realm)) node('props-studio-realm').value = chosen.realm;
  }

  function close() {
    if (host?.open) host.close();
  }

  return { open, close, KINDS, FIELDS };
}));
