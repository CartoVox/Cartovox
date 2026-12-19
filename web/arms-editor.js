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
  const tr = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\|[a-z][a-z0-9-]*$/, '')
      .replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const LINE_LABELS = {plain: 'Straight line', wavy: 'Wavy line'};
  // "Key" alone is a map's key; the charge is the object.
  const MESSAGES = Object.fromEntries(['Scroll','Ring','Label','Lock','Quarter','Key','English','Horse','Rose','Apple','Arrow']
    .map(word => [word.toLowerCase(), word+'|arms']));
  const lineTitle = line => tr(LINE_LABELS[line] || line[0].toUpperCase()+line.slice(1)+' line');
  const tierced = division => division.startsWith('tierced') || division === 'per pall inverted';
  const arrangements = {two: 'Two in pale', three: 'Two and one', four: 'Four quarterly'};
  const titled = (value) => tr(MESSAGES[value]
    || LABELS[value] || String(value).charAt(0).toUpperCase() + String(value).slice(1));

  /* The design the controls describe, in world/heraldry.py's shape. */
  function specFrom(values) {
    const divided = values.division !== 'plain';
    const spec = {shape: values.shape, field: {division: values.division,
      tinctures: divided ? [values.tincture, values.second] : [values.tincture]}};
    if (!divided && values.ordinary) spec.ordinary = {kind: values.ordinary, line: values.line || 'plain', tincture: values.ordinaryTincture};
    if (values.charge) spec.charge = {kind: values.charge, arrangement: values.arrangement || 'one',
      tincture: divided ? 'counterchanged' : values.chargeTincture};
    if (values.version === 2 || (spec.ordinary?.line === 'wavy'
        && !['fess','pale','bend','bend sinister','chief','chevron'].includes(values.ordinary))) spec.version = 2;
    if (divided) {
      if (tierced(values.division)) spec.field.tinctures.push(values.third);
      if (values.partition && values.partition !== 'plain') spec.field.line = values.partition;
      if (values.count) spec.field.count = Number(values.count);
      if (spec.charge && values.chargeTincture === 'proper') spec.charge.tincture = 'proper';
    }
    if (values.ornaments && Object.keys(values.ornaments).length) spec.ornaments = values.ornaments;
    return spec;
  }

  function create({document: doc, state, fetch: request, escapeHtml, save}) {
    const node = id => doc.getElementById(id);
    const control = name => node('le-arms-'+name);
    const get = name => control(name).value;
    const external = ['helm','coronet','crest','left','right','compartment','motto'];
    let specVersion, mottoTimer;
    let data = null, current = null, epoch = 0, previewing = 0, mounted = false, valid = false;
    // Every house's and place's arms as last read, and which one the
    // controls are editing (`current.group` set) instead of the realm's.
    let more = null, shownArms = null, savedImage = '';
    const words = row => globalThis.AtlasInterfaceLanguage?.blazon?.(row) ?? row.blazon;
    function showSubject(row) {
      control('image').alt = tr('Arms of {name}', {name: row.name});
      control('realm').textContent = row.name;
      if (row.group) {
        node('le-arms-origin').textContent = row.image ? tr('Your imported picture for {name}.', {name: row.name})
          : row.authored ? tr('Your arms for {name}.', {name: row.name})
            : (row.group === 'houses' ? tr('Drawn from the house’s realm and the meaning of its name.')
              : tr('Drawn from its realm’s colour and its own charge.'));
      } else {
        node('le-arms-origin').textContent = row.image ? tr('Your imported picture.')
          : row.authored ? tr('Your arms for this realm.') : tr('Drawn from the realm\'s colour, land and rule.');
      }
    }
    function showBlazon(row) {
      shownArms = row;
      // An imported picture has no blazon of its own; the drawn design's
      // words would describe something else.
      node('le-arms-blazon').textContent = row.image ? '' : words(row);
    }
    // The world the arms in `data` were read from: the active world may
    // change, or be none, while they are read.
    let dataWorld = null;
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);
    const viewBox = () => node('le-arms')?.querySelector('.le-arms-view');

    function options(values, chosen, blank, label = titled) {
      return (blank ? `<option value="">${escapeHtml(blank)}</option>` : '')
        + values.map(value => `<option value="${escapeHtml(value)}"${value === chosen ? ' selected' : ''}>${escapeHtml(label(value))}</option>`).join('');
    }
    function tinctures(chosen, solids = false) {
      return (data?.options?.tinctures || []).filter(row => !solids || !row.fur).map(row =>
        `<option value="${row.id}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(titled(row.id))}${row.metal ? ` ${escapeHtml(tr('(metal)'))}` : ''}</option>`).join('');
    }
    function status(text, values) { const line = node('le-arms-status'); if (line) line.textContent = tr(text, values); }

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
        <div class="arms-workbench">
        <div class="arms-proof">
        <figure class="le-arms-view realm-design-preview" aria-label="Arms preview" data-i18n-attrs="aria-label">
          <div class="realm-design-art"><img id="le-arms-image" loading="lazy" alt=""></div>
          <figcaption tabindex="0">
            <h4 id="le-arms-realm" class="realm-design-name"></h4>
            <p id="le-arms-blazon" class="le-arms-blazon"></p>
            <p id="le-arms-origin" class="side-note" data-keep-note></p>
          </figcaption>
        </figure>
        <div class="btn-row arms-tools">
          <button type="button" class="btn btn-sm" id="le-arms-random" data-i18n="Random arms" title="Draw a new design without changing the saved arms." data-i18n-attrs="title">Random arms</button>
          <button type="button" class="btn btn-sm" id="le-arms-variation" data-i18n="Variation" title="Try another design with these tinctures and ornaments." data-i18n-attrs="title">Variation</button>
          <button type="button" class="btn btn-ghost btn-sm" id="le-arms-svg" title="Download SVG" data-i18n-attrs="title">SVG</button>
          <button type="button" class="btn btn-ghost btn-sm" id="le-arms-png" title="Download PNG" data-i18n-attrs="title">PNG</button>
        </div>
        </div>
        <div class="le-arms-controls">
          <fieldset class="realm-design-fields">
            <legend data-i18n="Shield &amp; field">Shield &amp; field</legend>
            <label data-i18n="Shield shape">Shield shape<select id="le-arms-shape" aria-label="Shield" data-i18n-attrs="aria-label"></select></label>
            <label data-i18n="Field division">Field division<select id="le-arms-division" aria-label="Field" data-i18n-attrs="aria-label"></select></label>
            <label data-i18n="Field tincture">Field tincture<select id="le-arms-tincture" aria-label="Field tincture" data-i18n-attrs="aria-label"></select></label>
            <label data-i18n="Second tincture">Second tincture<select id="le-arms-second" aria-label="Second tincture" data-i18n-attrs="aria-label"></select></label>
            <label data-i18n="Third tincture" hidden>Third tincture<select id="le-arms-third" title="Choose the third colour of this three-part field." data-i18n-attrs="title"></select></label>
            <label data-i18n="Line of partition" hidden>Line of partition<select id="le-arms-partition" title="Shape the edges between the field tinctures." data-i18n-attrs="title"></select></label>
            <label data-i18n="Pieces" hidden>Pieces<select id="le-arms-count" title="Set how many pieces divide the field." data-i18n-attrs="title"></select></label>
          </fieldset>
          <fieldset class="realm-design-fields">
            <legend data-i18n="Ordinary">Ordinary</legend>
            <label data-i18n="Ordinary">Ordinary<select id="le-arms-ordinary" aria-label="Ordinary" data-i18n-attrs="aria-label"></select></label>
            <label data-i18n="Line style">Line style<select id="le-arms-line" aria-label="Line of the ordinary" data-i18n-attrs="aria-label"></select></label>
            <label class="realm-design-wide" data-i18n="Ordinary tincture">Ordinary tincture<select id="le-arms-ordinary-tincture" aria-label="Tincture of the ordinary" data-i18n-attrs="aria-label"></select></label>
          </fieldset>
          <fieldset class="realm-design-fields">
            <legend data-i18n="Charge">Charge</legend>
            <details class="realm-design-wide arms-browser" id="le-arms-browser">
              <summary data-i18n="Browse charges">Browse charges</summary>
              <label data-i18n="Search charges">Search charges<input type="search" id="le-arms-search" title="Find a charge by name or group and select its picture." data-i18n-attrs="title" autocomplete="off"></label>
              <div id="le-arms-gallery"></div>
            </details>
            <label class="realm-design-wide" data-i18n="Charge">Charge<select id="le-arms-charge" aria-label="Charge" data-i18n-attrs="aria-label"></select></label>
            <label class="realm-design-wide" data-i18n="Arrangement">Arrangement<select id="le-arms-arrangement" aria-label="How many charges" data-i18n-attrs="aria-label"></select></label>
            <label class="realm-design-wide" data-i18n="Charge tincture">Charge tincture<select id="le-arms-charge-tincture" aria-label="Tincture of the charges" data-i18n-attrs="aria-label"></select></label>
          </fieldset>
          <details class="arms-ornaments">
            <summary data-i18n="External ornaments">External ornaments</summary>
            <div class="realm-design-fields">
              <label data-i18n="Helm">Helm<select id="le-arms-helm" title="Place a helm of this rank above the shield." data-i18n-attrs="title"></select></label>
              <label data-i18n="Coronet">Coronet<select id="le-arms-coronet" title="Add the coronet of this rank above the shield or helm." data-i18n-attrs="title"></select></label>
              <label class="realm-design-wide" data-i18n="Crest on a torse">Crest on a torse<select id="le-arms-crest" title="Set the figure that stands on the twisted wreath." data-i18n-attrs="title"></select></label>
              <label class="arms-crown realm-design-wide"><input type="checkbox" id="le-arms-crown" title="Add a crown above the other ornaments." data-i18n-attrs="title"><span data-i18n="Crown">Crown</span></label>
              <label data-i18n="Mantling">Mantling<select id="le-arms-mantling" title="Drape cloth of this colour behind the shield." data-i18n-attrs="title"></select></label>
              <label data-i18n="Lining">Lining<select id="le-arms-lining" title="Choose the colour inside the folds of the cloth." data-i18n-attrs="title"></select></label>
              <label data-i18n="Dexter supporter">Dexter supporter<select id="le-arms-left" title="Place a beast on the viewer’s left." data-i18n-attrs="title"></select></label>
              <label data-i18n="Sinister supporter">Sinister supporter<select id="le-arms-right" title="Place a beast on the viewer’s right." data-i18n-attrs="title"></select></label>
              <label data-i18n="Compartment">Compartment<select id="le-arms-compartment" title="Choose the ground beneath the shield and supporters." data-i18n-attrs="title"></select></label>
              <label data-i18n="Motto scroll">Motto scroll<input type="text" maxlength="80" id="le-arms-motto" title="Write a motto on a scroll below the shield. Leave it empty to remove the scroll." data-i18n-attrs="title"></label>
            </div>
          </details>
        <div class="realm-design-footer">
          <div class="btn-row realm-design-actions">
            <button type="button" id="le-arms-keep" class="btn btn-primary btn-sm" disabled data-i18n="Keep these arms">Keep these arms</button>
            <button type="button" id="le-arms-world" class="btn btn-ghost btn-sm" disabled data-i18n="Use the world&#x27;s arms">Use the world's arms</button>
            <button type="button" id="le-arms-import" class="btn btn-ghost btn-sm" data-i18n="Import a picture">Import a picture</button>
            <input type="file" id="le-arms-import-file" accept="image/png,image/jpeg,image/svg+xml" hidden>
          </div>
          <p id="le-arms-status" class="side-note realm-design-status" role="status"></p>
        </div>
        </div>
        </div>
        <details id="le-arms-more" class="le-arms-more">
          <summary data-i18n="Arms of houses, towns and provinces">Arms of houses, towns and provinces</summary>
          <p class="side-note" data-keep-note data-i18n="Each noble house on the character pages bears its realm’s colour and a charge read from its name’s meaning; a cadet house bears its parent’s arms differenced. Each realm seat, regional centre and province bears its realm’s colour in chief and a charge of its own. Drawn into the world’s arms folder.">Each noble house on the character pages bears its realm’s colour and a charge read from its name’s meaning; a cadet house bears its parent’s arms differenced. Each realm seat, regional centre and province bears its realm’s colour in chief and a charge of its own. Drawn into the world’s arms folder.</p>
          <div id="le-arms-more-list" class="le-arms-more-list"></div>
        </details>`;
      realm.after(group);
      group.closest?.('.lore-editor-body')?.classList.add('has-arms');
      doc.defaultView?.addEventListener?.('atlas:interface-language-changed', () => {
        if (shownArms) showBlazon(shownArms);
        if (current && data) {
          showSubject(current);
          const draft = drafts.get(draftKey(current));
          fill(draft || current.spec);
          if (draft) changed();
        }
        if (more && node('le-arms-more').open) renderMore(node('le-arms-more-list'));
      });
      node('le-arms-more').addEventListener('toggle', () => { if (node('le-arms-more').open) loadMore(); });
      node('le-arms-more-list').addEventListener('click', event => {
        const file = event.target.closest?.('[data-more-arms]');
        if (file) downloadMore(file.dataset.moreArms, file.dataset.format, file.dataset.name);
        const editing = event.target.closest?.('[data-edit-arms]');
        if (editing) editMore(editing.dataset.armsGroup, editing.dataset.editArms);
      });
      group.addEventListener('change', event => {
        if (event.target === control('division')) counts();
        if (event.target.tagName === 'SELECT' || event.target === control('crown')) changed();
      });
      control('motto').addEventListener('input', () => {
        clearTimeout(mottoTimer);
        previewing++;
        setValid(false);
        drafts.set(draftKey(current), specFrom(values()));
        mottoTimer = setTimeout(() => changed(), 180);
      });
      control('browser').addEventListener('toggle', gallery);
      control('search').addEventListener('input', gallery);
      control('gallery').addEventListener('click', event => {
        const button = event.target.closest('[data-figure]');
        if (!button || current?.image) return;
        control('charge').value = button.dataset.figure;
        control('browser').open = false;
        control('charge').focus();
        changed();
      });
      for (const action of ['random','variation']) control(action).addEventListener('click', () => changed(action));
      for (const format of ['svg','png']) control(format).addEventListener('click', () => download(format));
      node('le-realm-select').addEventListener('change', show);
      node('le-arms-keep').addEventListener('click', keep);
      node('le-arms-world').addEventListener('click', useWorlds);
      node('le-arms-import').addEventListener('click', () => node('le-arms-import-file').click());
      node('le-arms-import-file').addEventListener('change', event => {
        const file = event.target.files?.[0];
        if (file) importPicture(file);
      });
      // The lore editor rewrites the realm list whenever the world's lore is
      // read again: the arms follow.
      new MutationObserver(() => load()).observe(node('le-realm-select'), {childList: true});
      const visibility = new MutationObserver(showSavedImage);
      visibility.observe(group, {attributes: true, attributeFilter: ['hidden']});
      visibility.observe(node('lore-editor'), {attributes: true, attributeFilter: ['open']});
      visibility.observe(node('tab-dossier'), {attributes: true, attributeFilter: ['class']});
      return true;
    }

    /* Every house's and place's arms (world/heraldry.py more_arms), read
       when the section is opened. */
    async function loadMore() {
      const list = node('le-arms-more-list');
      const worldId = state.activeWorldId;
      if (!list || !worldId) return;
      list.innerHTML = `<p class="side-note">${escapeHtml(tr('Drawing the arms…'))}</p>`;
      try {
        const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/arms/more`);
        const body = await answer.json().catch(() => ({}));
        if (!answer.ok) throw new Error(body.error || tr('The arms could not be drawn'));
        if (state.activeWorldId !== worldId) return;
        more = {houses: body.houses, places: body.places};
        renderMore(list);
      } catch (error) {
        list.innerHTML = `<p class="side-note">${escapeHtml(error.message)}</p>`;
      }
    }

    function renderMore(list) {
      const card = (row, group) => `<figure class="le-arms-more-card">${row.svg}
        <figcaption><strong>${escapeHtml(row.name)}</strong>
          ${row.realm ? `<span class="side-note">${escapeHtml(row.realm)}</span>` : ''}
          ${row.cadet_of ? `<span class="side-note">${escapeHtml(tr('cadet of {house}', {house: row.cadet_of}))}</span>` : ''}
          ${row.image ? `<span class="side-note">${escapeHtml(tr('Your imported picture'))}</span>`
            : row.authored ? `<span class="side-note">${escapeHtml(tr('Your arms'))}</span>` : ''}
          <span>${escapeHtml(words(row))}</span>
          <span class="btn-row"><button type="button" class="btn btn-ghost btn-sm" data-edit-arms="${escapeHtml(row.id)}" data-arms-group="${group}" aria-label="${escapeHtml(tr('Edit the arms of {name}', {name: row.name}))}">${escapeHtml(tr('Edit'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-more-arms="${escapeHtml(row.id)}" data-format="svg" data-name="${escapeHtml(row.name)}" aria-label="${escapeHtml(tr('Download the arms of {name} as SVG', {name: row.name}))}">SVG</button>
          <button type="button" class="btn btn-ghost btn-sm" data-more-arms="${escapeHtml(row.id)}" data-format="png" data-name="${escapeHtml(row.name)}" aria-label="${escapeHtml(tr('Download the arms of {name} as PNG', {name: row.name}))}">PNG</button></span></figcaption></figure>`;
      const towns = more.places.filter(row => row.kind === 'town');
      const provinces = more.places.filter(row => row.kind === 'province');
      const section = (title, rows, empty, group) => `<h4>${escapeHtml(tr(title))}</h4>${rows.length
        ? `<div class="le-arms-more-grid">${rows.map(row => card(row, group)).join('')}</div>` : `<p class="side-note">${escapeHtml(tr(empty))}</p>`}`;
      list.innerHTML = section('Noble houses', more.houses, 'No character page names a house yet.', 'houses')
        + section('Seats and regional centres', towns, 'No realm seat is recorded.', 'places')
        + section('Provinces', provinces, 'No provinces are recorded.', 'places');
    }

    /* The controls take a house's or a place's arms; choosing a realm again
       gives them back to the realm. */
    function editMore(group, id) {
      const row = (more?.[group] || []).find(item => item.id === id);
      if (!row || !data) return;
      current = {...row, group};
      savedImage = '';
      node('le-arms-image').src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(row.svg);
      showSubject(current);
      showBlazon(row);
      fill(row.spec);
      setValid(!row.image);
      node('le-arms-keep').disabled = true;
      node('le-arms-world').disabled = !row.authored;
      status('');
      if (!row.image) resumeDraft();
      viewBox()?.scrollIntoView?.({block: 'nearest'});
    }

    /* The author's arms for houses and places, as the lore save keeps them. */
    function armsOverrides(group) {
      state.loreOverrides = state.loreOverrides || {};
      const arms = state.loreOverrides.arms = state.loreOverrides.arms || {};
      return (arms[group] = arms[group] || {});
    }

    /* The author's imported pictures for houses and places. */
    function armsImagesOverrides(group) {
      state.loreOverrides = state.loreOverrides || {};
      const images = state.loreOverrides.arms_images = state.loreOverrides.arms_images || {};
      return (images[group] = images[group] || {});
    }

    function readPicture(file) {
      return new Promise((resolve, reject) => {
        const reader = new doc.defaultView.FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error(tr('This picture could not be read.')));
        reader.readAsDataURL(file);
      });
    }

    /* An imported SVG needs a PNG beside it for the manuscript exports;
       drawing it on a canvas here is the app's only SVG renderer. */
    function rasterise(data) {
      return new Promise((resolve, reject) => {
        const ImageCtor = doc.defaultView?.Image;
        if (!ImageCtor) { reject(new Error(tr('The SVG picture could not be drawn.'))); return; }
        const image = new ImageCtor();
        image.onload = () => {
          try {
            const scale = Math.min(1, 2048 / Math.max(image.naturalWidth || 300, image.naturalHeight || 300));
            const canvas = doc.createElement('canvas');
            canvas.width = Math.max(1, Math.round((image.naturalWidth || 300) * scale));
            canvas.height = Math.max(1, Math.round((image.naturalHeight || 300) * scale));
            canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
            resolve(canvas.toDataURL('image/png'));
          } catch (error) { reject(error); }
        };
        image.onerror = () => reject(new Error(tr('The SVG picture could not be drawn.')));
        image.src = data;
      });
    }

    async function importPicture(file) {
      if (!file || !current) return;
      const worldId = state.activeWorldId, group = current.group || 'realms';
      const target = current.id, name = current.name, button = node('le-arms-import');
      status(tr('Reading the picture…'));
      try {
        const data = await readPicture(file);
        const body = {target, group, data, name: file.name};
        if (file.type === 'image/svg+xml' || /\.svg$/i.test(file.name)) body.raster = await rasterise(data);
        const {response, value} = await trackWork(async () => {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/arms/import`, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
          return {response: answer, value: await answer.json()};
        }, {control: button, working: tr('Importing…')});
        if (!response.ok) throw Error(value.error || tr('The picture could not be imported'));
        if (worldId !== state.activeWorldId) return;
        if (group === 'realms') {
          state.loreOverrides = state.loreOverrides || {};
          state.loreOverrides.realms = state.loreOverrides.realms || {};
          const record = state.loreOverrides.realms[target] = {...(state.loreOverrides.realms[target] || {})};
          record.arms_image = value.image;
        } else {
          armsImagesOverrides(group)[target] = value.image;
        }
        const saved = await trackWork(() => save(`the imported arms of ${name}`), {
          control: button, working: tr('Keeping…'),
        });
        if (!saved) return;
        if (group !== 'realms') await afterMore(target, group, tr('Imported a picture for {name}.', {name}));
        else { await load(); status(tr('Imported a picture for {name}.', {name})); }
      } catch (error) { status(error.message); }
      finally {
        const input = node('le-arms-import-file');
        if (input) input.value = '';
      }
    }

    async function afterMore(id, group, message) {
      await loadMore();
      if ((more?.[group] || []).some(row => row.id === id)) editMore(group, id);
      status(message);
    }

    async function downloadMore(id, format, name) {
      const worldId = state.activeWorldId;
      if (!worldId) return;
      try {
        const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/arms/more/file?id=${encodeURIComponent(id)}&format=${encodeURIComponent(format)}`);
        if (!answer.ok) throw new Error((await answer.json().catch(() => ({}))).error || tr('The download could not be made'));
        Helpers.saveBlob(await answer.blob(), `${Helpers.safeFilename(tr('Arms of {name}', {name}))}.${format}`, {document: doc, attach: false});
      } catch (error) { status(error.message); }
    }

    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (data?.realms || []).find(row => row.id === value || row.name === value) || null;
    };

    function counts(value) {
      const list = data.options.counts[get('division')] || [];
      control('count').innerHTML = options(list, value || (['barry','gyronny'].includes(get('division')) ? 8 : 6), '', String);
      control('count').parentElement.hidden = !list.length;
    }

    function gallery() {
      if (!control('browser').open || !data) return;
      const query = get('search').trim().toLocaleLowerCase();
      const {groups, motifs} = data.options;
      control('gallery').innerHTML = Object.entries(groups).map(([group, names]) => {
        const results = names.filter(k => [group, k, titled(group), titled(k)]
          .some(word => word.toLocaleLowerCase().includes(query)));
        if (!results.length) return '';
        return `<h5>${escapeHtml(titled(group))}</h5><div class="arms-samples">${results.map(k => {
          const paths = motifs[k].map(d => `<path fill-rule="evenodd" d="${escapeHtml(d)}"/>`).join('');
          return `<button type="button" class="btn btn-ghost" data-figure="${escapeHtml(k)}" aria-pressed="${k === get('charge')}">
            <svg aria-hidden="true" viewBox="-72 -72 144 144" fill="currentColor">${paths}</svg>
            ${escapeHtml(titled(k))}</button>`;
        }).join('')}</div>`;
      }).join('') || `<p>${escapeHtml(tr('No matching charges'))}</p>`;
    }

    function grouped(chosen, blank) {
      return options([], '', blank) + Object.entries(data.options.groups).map(([group, kinds]) =>
        `<optgroup label="${escapeHtml(titled(group))}">${options(kinds, chosen)}</optgroup>`).join('');
    }

    function fill(spec) {
      clearTimeout(mottoTimer);
      previewing++;
      specVersion = spec.version;
      const o = data.options, extras = spec.ornaments || {};
      const [first, second, third] = spec.field.tinctures;
      const alternative = o.tinctures.find(row => row.metal !== o.tinctures.find(t => t.id === first)?.metal)?.id;
      control('shape').innerHTML = options(o.shapes, spec.shape);
      control('division').innerHTML = options(o.divisions, spec.field.division);
      control('tincture').innerHTML = tinctures(first);
      control('second').innerHTML = tinctures(second || alternative);
      control('third').innerHTML = tinctures(third || ['gules','azure','vert'].find(t => ![first,second].includes(t)));
      control('partition').innerHTML = options(o.lines, spec.field.line || 'plain', '', lineTitle);
      counts(spec.field.count);
      control('ordinary').innerHTML = options(o.ordinaries, spec.ordinary?.kind, tr('No ordinary'));
      control('line').innerHTML = options(o.lines, spec.ordinary?.line || 'plain', '', lineTitle);
      control('ordinary-tincture').innerHTML = tinctures(spec.ordinary?.tincture || alternative);
      control('charge').innerHTML = grouped(spec.charge?.kind, tr('No charge'));
      control('arrangement').innerHTML = options(o.arrangements, spec.charge?.arrangement || 'one', '',
        key => arrangements[key] ? tr(arrangements[key]) : titled(key));
      const ink = spec.charge?.tincture || alternative;
      control('charge-tincture').innerHTML = tinctures(ink) + options(['proper','counterchanged'], ink);
      for (const [name, list] of Object.entries({helm:o.helms, coronet:o.coronets, compartment:o.compartments,
        left:o.groups.Beasts, right:o.groups.Beasts})) control(name).innerHTML = options(list, extras[name], tr('None'));
      control('crest').innerHTML = grouped(extras.crest, tr('None'));
      control('mantling').innerHTML = options([], '', tr('None')) + tinctures(extras.mantling?.[0], true);
      control('lining').innerHTML = tinctures(extras.mantling?.[1] || 'argent', true);
      control('crown').checked = !!extras.crown;
      control('motto').value = extras.motto || '';
      gallery();
      enable();
    }

    function values() {
      const ornaments = Object.fromEntries(external.filter(k => get(k)).map(k => [k,get(k)]));
      if (control('crown').checked) ornaments.crown = true;
      if (get('mantling')) ornaments.mantling = [get('mantling'),get('lining')];
      return {version:specVersion, shape:get('shape'), division:get('division'), partition:get('partition'),
        count:get('count'), tincture:get('tincture'), second:get('second'), third:get('third'),
        ordinary:get('ordinary'), line:get('line'), ordinaryTincture:get('ordinary-tincture'),
        charge:get('charge'), arrangement:get('arrangement'), chargeTincture:get('charge-tincture'), ornaments};
    }

    function setValid(value) {
      valid = value;
      if (!valid) control('keep').disabled = true;
      for (const key of ['variation','svg','png']) control(key).disabled = !valid;
    }

    function enable() {
      const v = values(), divided = v.division !== 'plain';
      const imported = Boolean(current?.image);
      control('random').disabled = imported;
      control('browser').hidden = imported;
      for (const input of node('le-arms').querySelectorAll('.le-arms-controls :is(select,input)')) input.disabled = imported;
      control('second').disabled = imported || !divided;
      control('third').parentElement.hidden = !tierced(v.division);
      control('partition').parentElement.hidden = !divided;
      control('ordinary').disabled = imported || divided;
      control('line').disabled = control('ordinary-tincture').disabled = imported || divided || !v.ordinary;
      control('arrangement').disabled = control('charge-tincture').disabled = imported || !v.charge;
      control('lining').disabled = imported || !v.ornaments.mantling;
      const inks = control('charge-tincture');
      for (const option of inks.options) {
        option.hidden = option.disabled = divided ? !['proper','counterchanged'].includes(option.value)
          : option.value === 'counterchanged';
      }
      if (divided && v.chargeTincture !== 'proper') inks.value = 'counterchanged';
      else if (!divided && v.chargeTincture === 'counterchanged') {
        inks.value = data.options.tinctures.find(t => t.metal !== data.options.tinctures.find(x => x.id === v.tincture)?.metal).id;
      }
    }

    /* Arms designed but not kept, per realm, house or place, so choosing
       another realm (or a house in the gallery) and coming back finds the
       design where it was left rather than quietly gone. */
    const drafts = new Map();
    let draftsWorld = null;
    const draftKey = row => (row ? `${row.group || 'realms'}:${row.id}` : '');

    function resumeDraft() {
      if (current?.image) return false;
      const draft = drafts.get(draftKey(current));
      if (!draft) return false;
      fill(draft);
      changed();
      return true;
    }

    function showSavedImage() {
      // The realm list refreshes even in Flags, when the disclosure is
      // closed, or before the Compendium workspace becomes active.
      if (!savedImage || dataWorld !== state.activeWorldId || node('le-arms')?.hidden
          || !node('lore-editor')?.open || !node('tab-dossier')?.classList.contains('active')) return;
      const image = node('le-arms-image');
      if (image.getAttribute('src') !== savedImage) image.src = savedImage;
    }

    function show() {
      previewing++;
      clearTimeout(mottoTimer);
      current = chosen();
      const image = node('le-arms-image');
      if (!current) {
        setValid(false);
        control('random').disabled = true;
        shownArms = null;
        savedImage = '';
        node('le-arms-realm').textContent = '';
        image.removeAttribute('src');
        node('le-arms-blazon').textContent = data ? tr('Choose a realm above.') : '';
        node('le-arms-origin').textContent = '';
        node('le-arms-keep').disabled = node('le-arms-world').disabled = true;
        return;
      }
      const stamp = current.image ? `${current.image.file}:${epoch}` : current.blazon;
      savedImage = `/api/worlds/${encodeURIComponent(dataWorld)}/file/${current.path}?v=${encodeURIComponent(stamp)}`;
      showSavedImage();
      showSubject(current);
      showBlazon(current);
      fill(current.spec);
      setValid(!current.image);
      node('le-arms-keep').disabled = true;
      node('le-arms-world').disabled = !current.authored;
      status('');
      if (!current.image) resumeDraft();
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
        if (!response.ok) throw Error(value.error || tr('The arms could not be read'));
        if (version !== epoch || worldId !== state.activeWorldId) return;
        data = value;
        dataWorld = worldId;
        if (draftsWorld !== worldId) { drafts.clear(); draftsWorld = worldId; }
        show();
      } catch (error) { if (version === epoch) status(error.message); }
    }

    async function download(format) {
      if (!valid || !current) return;
      const name = current.name, spec = shownArms?.spec || current.spec;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/arms/preview`, {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({spec, format})});
        if (!response.ok) throw Error(tr('The download could not be made'));
        const png = format === 'png' && response.headers.get('Content-Type')?.includes('image/png');
        const drawing = png ? null : await response.json();
        if (!png && !drawing?.svg) throw Error(tr(drawing?.reason || 'The download could not be made'));
        const blob = png ? await response.blob() : new Blob([drawing.svg], {type: 'image/svg+xml'});
        Helpers.saveBlob(blob, `${Helpers.safeFilename(tr('Arms of {name}', {name}))}.${format}`, {document: doc, attach: false});
      } catch (error) { status(error.message); }
    }

    async function changed(action) {
      clearTimeout(mottoTimer);
      enable();
      if (!current) return;
      const spec = specFrom(values()), version = ++previewing, world = state.activeWorldId;
      setValid(false);
      if (!action) drafts.set(draftKey(current), spec);
      status(tr('Drawing…'));
      try {
        const { response, value } = await trackWork(async () => {
          const answer = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/arms/preview`, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({spec,action})});
          return { response: answer, value: await answer.json() };
        }, { region: viewBox(), notice: false });
        if (version !== previewing || state.activeWorldId !== world) return;
        if (!response.ok) throw Error(value.error || tr('These arms could not be drawn'));
        if (!value.valid) {
          const reason = value.reason || '';
          status(reason.includes('one metal and one colour')
            ? tr('Use a metal and a colour, or choose a fur. Each part needs a different tincture.')
            : reason.includes('rule of tincture')
              ? (reason.startsWith('A ') || reason.includes('ordinary') ? tr('The ordinary breaks the rule of tincture') : tr('The charge breaks the rule of tincture'))
              : reason);
          return;
        }
        if (action) {
          drafts.set(draftKey(current), value.spec);
          fill(value.spec);
        }
        setValid(true);
        savedImage = '';
        node('le-arms-image').src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(value.svg);
        showBlazon(value);
        node('le-arms-keep').disabled = false;
        status(current.group ? tr('Not kept yet: Keep these arms to make them {name}’s.', {name: current.name})
          : tr('Not kept yet: Keep these arms to make them the realm\'s.'));
      } catch (error) { if (version === previewing) status(error.message); }
    }

    async function keep() {
      if (!current || !valid) return;
      const spec = shownArms.spec;
      drafts.delete(draftKey(current));
      if (current.group) {
        const {group, id, name} = current;
        armsOverrides(group)[id] = spec;
        delete armsImagesOverrides(group)[id];
        const kept = await trackWork(() => save(`the arms of ${name}`), {
          control: node('le-arms-keep'), working: tr('Keeping…'),
        });
        node('le-arms-keep').disabled = true;
        if (kept) await afterMore(id, group, tr('Kept as the arms of {name}.', {name}));
        return;
      }
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.realms = state.loreOverrides.realms || {};
      const record = {...(state.loreOverrides.realms[current.id] || {}), arms: spec};
      delete record.arms_image;
      state.loreOverrides.realms[current.id] = record;
      const name = current.name;
      // The lore save reapplies the world's lore, so the button says it is
      // working until the redrawn arms are back.
      const kept = await trackWork(() => save(`the arms of ${name}`), {
        control: node('le-arms-keep'), working: tr('Keeping…'),
        notice: { title: tr('Still keeping the arms'),
                  detail: tr('The realm\'s lore is being reapplied; the dossier and Compendium redraw when it finishes.') },
      });
      node('le-arms-keep').disabled = true;
      if (kept) { await load(); status(tr('Kept as the arms of {name}.', {name})); }
    }

    async function useWorlds() {
      if (!current) return;
      drafts.delete(draftKey(current));
      if (current.group) {
        const {group, id, name} = current;
        delete armsOverrides(group)[id];
        delete armsImagesOverrides(group)[id];
        const restored = await trackWork(() => save(`going back to the world's arms for ${name}`), {
          control: node('le-arms-world'), working: tr('Restoring…'),
        });
        if (restored) await afterMore(id, group, tr('{name} bears the world’s arms again.', {name}));
        return;
      }
      const record = {...(state.loreOverrides?.realms?.[current.id] || {})};
      delete record.arms;
      delete record.arms_image;
      state.loreOverrides.realms[current.id] = record;
      const name = current.name;
      const restored = await trackWork(() => save(`going back to the world's arms for ${name}`), {
        control: node('le-arms-world'), working: tr('Restoring…'),
        notice: { title: tr('Still restoring the world\'s arms'),
                  detail: tr('The realm\'s lore is being reapplied; the dossier and Compendium redraw when it finishes.') },
      });
      if (restored) { await load(); status(tr("{name} bears the world's arms again.", {name})); }
    }

    return Object.freeze({load, mount});
  }

  return {create, specFrom};
}));
