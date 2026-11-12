/* Manuscript planning: the book's own planning vocabulary.

   Colour labels for chapters and scenes, custom scene fields, saved scene
   collections (a named Outline filter) and character facts that change
   from chapter to chapter, as Scrivener's labels and custom metadata,
   Ulysses' filters and Novelcrafter's progressions do. All of it lives in
   the book's manifest (world/manuscript/planning.py); each list is sent
   whole with `set_planning`. A chapter or scene names a label or a field
   by id, so renaming one renames it everywhere. */
(function attachAtlasManuscriptPlanning(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptPlanning = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptPlanningModule() {
  'use strict';

  // world/manuscript/planning.py LABEL_COLOURS; the stylesheet gives each a theme colour.
  const LABEL_COLOURS = Object.freeze(['red', 'orange', 'yellow', 'green', 'teal', 'blue', 'purple', 'grey']);
  const COLOUR_NAMES = Object.freeze({
    red: 'Red', orange: 'Orange', yellow: 'Yellow', green: 'Green',
    teal: 'Teal', blue: 'Blue', purple: 'Purple', grey: 'Grey',
  });
  const FILTER_KEYS = Object.freeze(['text', 'colour', 'status', 'field', 'field_value']);

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const fold = value => String(value || '').trim().toLocaleLowerCase();

  /* Does a scene of `chapter` pass the Outline filter? Text looks through
     the card's words, names and custom fields; a colour matches the
     scene's own label, or the chapter's when the scene has none. */
  function matches(scene, chapter, filter) {
    const want = filter || {};
    if (want.status && chapter?.status !== want.status) return false;
    if (want.colour && (scene?.colour || chapter?.colour || '') !== want.colour) return false;
    const fields = scene?.fields || {};
    if (want.field) {
      const value = fold(fields[want.field]);
      if (!value || (want.field_value && !value.includes(fold(want.field_value)))) return false;
    }
    if (want.text) {
      const needle = fold(want.text);
      const haystack = [scene?.title, scene?.summary, scene?.pov, scene?.location, scene?.when,
        ...(scene?.characters || []), ...(scene?.plotlines || []), ...Object.values(fields)];
      if (!haystack.some(value => fold(value).includes(needle))) return false;
    }
    return true;
  }

  function filtering(filter) {
    return FILTER_KEYS.some(key => String(filter?.[key] || '').trim());
  }

  /* Each character's facts as they stand at chapter `file` (the book's
     last with null): for every character and fact the value set at the
     latest chapter up to this one, over what the earlier books of the
     series leave standing (`series_facts`, each naming its `book`)
     (world/manuscript/planning.py facts_at). An empty value clears it. */
  function factsAt(book, file) {
    const order = new Map((book?.chapters || []).map((row, index) => [row.file, index]));
    const here = file === null ? order.size - 1 : order.get(file);
    if (here === undefined) return [];
    const standing = new Map();
    (book?.series_facts || []).forEach((row, position) => {
      standing.set(`${fold(row.character)}\u0000${fold(row.fact)}`, { at: -1, position: position - 1e6, row });
    });
    (book?.character_facts || []).forEach((row, position) => {
      const at = order.get(row.from);
      if (at === undefined || at > here) return;
      const key = `${fold(row.character)}\u0000${fold(row.fact)}`;
      const before = standing.get(key);
      if (!before || at > before.at || (at === before.at && position >= before.position)) standing.set(key, { at, position, row });
    });
    return [...standing.values()].filter(entry => entry.row.value)
      .sort((a, b) => a.row.character.localeCompare(b.row.character) || a.position - b.position)
      .map(entry => ({ ...entry.row, at: entry.at, here: entry.at === here }));
  }

  /* The Dramatis personae page (world/manuscript/planning.py
     dramatis_text): each character's facts as the book ends, both in
     alphabetical order. */
  function dramatisText(book) {
    const cast = new Map();
    const key = row => [fold(row.character), fold(row.fact)];
    const rows = factsAt(book, null).sort((a, b) => {
      const [left, right] = [key(a), key(b)];
      return left[0] < right[0] ? -1 : left[0] > right[0] ? 1 : left[1] < right[1] ? -1 : left[1] > right[1] ? 1 : 0;
    });
    for (const row of rows) {
      const key = fold(row.character);
      if (!cast.has(key)) cast.set(key, { name: row.character, facts: [] });
      cast.get(key).facts.push(`${row.fact}: ${row.value}`);
    }
    return [...cast.values()].map(entry => `**${entry.name}**\n${entry.facts.join(' · ')}`).join('\n\n');
  }

  /* Setup and payoff threads (world/manuscript/threads.py): every comment
     marked as one end of a named thread, by thread, in chapter order. The
     open chapter's own marks are its live comments. */
  function threadLanes(book, live = null) {
    const lanes = new Map();
    (book?.chapters || []).forEach((chapter, index) => {
      const notes = live && live.chapter === chapter.file ? live.annotations : chapter.annotations;
      for (const note of notes || []) {
        if (!String(note.thread || '').trim() || !['setup', 'payoff'].includes(note.role)) continue;
        const key = fold(note.thread);
        if (!lanes.has(key)) lanes.set(key, { name: note.thread, marks: [] });
        lanes.get(key).marks.push({ chapter: chapter.file, title: chapter.title || chapter.file, index, note: note.id, role: note.role });
      }
    });
    return [...lanes.values()].sort((a, b) => String(a.name).localeCompare(String(b.name)))
      .map(lane => {
        const setups = lane.marks.filter(mark => mark.role === 'setup').map(mark => mark.index);
        const payoffs = lane.marks.filter(mark => mark.role === 'payoff').map(mark => mark.index);
        const state = !payoffs.length ? 'open' : !setups.length || Math.min(...payoffs) < Math.min(...setups) ? 'early' : 'kept';
        return { ...lane, state };
      });
  }

  /* Scene ratings, as yWriter charts them: every scene field the book
     marks as a 1-10 scale (Tension, Humour, Pace) is a line across the
     book's scenes in reading order. A scene without a rating leaves a
     gap in that line; `keep`, the Outline's filter, narrows the scenes. */
  const RATING_COLOURS = Object.freeze(['blue', 'red', 'green', 'orange', 'purple', 'teal', 'yellow', 'grey']);

  function rating(value) {
    const text = String(value ?? '').trim();
    const number = Number(text);
    return text && Number.isInteger(number) && number >= 1 && number <= 10 ? number : null;
  }

  function ratingSeries(book, keep = null) {
    const scales = (book?.scene_fields || []).filter(row => row.scale);
    const scenes = [];
    const starts = [];
    (book?.chapters || []).forEach((chapter, chapterIndex) => {
      let first = true;
      (chapter.scenes || []).forEach((scene, index) => {
        if (keep && !keep(scene, chapter)) return;
        if (first) starts.push({ at: scenes.length, number: chapterIndex + 1, title: chapter.title || chapter.file });
        first = false;
        scenes.push({ chapter: chapter.file, chapterNumber: chapterIndex + 1, chapterTitle: chapter.title || chapter.file,
          index, title: scene.title || '', fields: scene.fields || {} });
      });
    });
    const series = scales.map((field, order) => ({
      id: field.id, name: field.name, colour: RATING_COLOURS[order % RATING_COLOURS.length],
      points: scenes.map((scene, at) => ({ at, value: rating(scene.fields[field.id]) }))
        .filter(point => point.value !== null),
    }));
    return { scenes: scenes.map(({ fields, ...scene }) => scene), series, starts };
  }

  /* The ratings as rows for a spreadsheet or a Markdown table: a header,
     then a row per rated scene in reading order -- its chapter's number
     and title, its scene number and title, and each field's rating. */
  function ratingRows(model, heads) {
    const rows = [[heads.chapter, heads.chapterTitle, heads.scene, heads.title, ...model.series.map(row => row.name)]];
    model.scenes.forEach((scene, at) => {
      const values = model.series.map(row => row.points.find(point => point.at === at)?.value ?? '');
      if (values.every(value => value === '')) return;
      rows.push([scene.chapterNumber, scene.chapterTitle, scene.index + 1, scene.title, ...values]);
    });
    return rows;
  }

  function ratingCsv(rows) {
    const cell = value => {
      const text = String(value ?? '');
      return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    };
    return rows.map(row => row.map(cell).join(',')).join('\r\n') + '\r\n';
  }

  function ratingMarkdown(rows, title) {
    const cell = value => String(value ?? '').replace(/\|/g, '\\|').replace(/\s+/g, ' ');
    const [head, ...body] = rows;
    return [`# ${title}`, '', `| ${head.map(cell).join(' | ')} |`, `|${head.map(() => ' --- ').join('|')}|`,
      ...body.map(row => `| ${row.map(cell).join(' | ')} |`)].join('\n') + '\n';
  }

  /* Character arcs, as Plottr and Campfire chart them
     (world/manuscript/arcs.py): each character's beats -- what they want,
     what they need, a turning point, how they stand -- in reading order,
     each tied to a chapter and, once placed, one of its scenes.
     `chapters` may carry the open chapter's live scenes. */
  const ARC_KINDS = Object.freeze(['want', 'need', 'turn', 'state']);
  const ARC_KIND_NAMES = Object.freeze({ want: 'Want', need: 'Need', turn: 'Turning point', state: 'Where they stand' });

  function arcRows(book, chapters = book?.chapters || []) {
    const order = new Map(chapters.map((row, index) => [row.file, index]));
    const people = new Map();
    (book?.character_arcs || []).forEach((beat, position) => {
      const at = order.get(beat.chapter);
      if (at === undefined) return;
      const sceneIndex = beat.scene ? (chapters[at].scenes || []).findIndex(scene => scene.id === beat.scene) : -1;
      const key = fold(beat.character);
      if (!people.has(key)) people.set(key, { name: beat.character, beats: [] });
      people.get(key).beats.push({ ...beat, at, sceneIndex, position, placed: sceneIndex >= 0 });
    });
    const place = beat => (beat.sceneIndex < 0 ? 1e6 : beat.sceneIndex);
    return [...people.values()].map(row => ({
      ...row, beats: row.beats.sort((a, b) => a.at - b.at || place(a) - place(b) || a.position - b.position),
    })).sort((a, b) => a.name.localeCompare(b.name));
  }

  /* How a character stands at chapter `file`: the latest State beat up to it. */
  function arcStateAt(book, character, file) {
    const row = arcRows(book).find(entry => fold(entry.name) === fold(character));
    const here = (book?.chapters || []).findIndex(chapter => chapter.file === file);
    if (!row || here < 0) return null;
    return row.beats.filter(beat => beat.kind === 'state' && beat.at <= here).pop() || null;
  }

  function create(ctx) {
    const { view, ids, hub, deps, el, listen, setHtml } = ctx;
    const { escapeHtml, announceInteraction } = deps;
    const runCommand = (...args) => hub.runCommand(...args);
    const currentBook = () => hub.currentBook?.() || null;

    const filter = { text: '', colour: '', status: '', field: '', field_value: '' };
    let filterOwner = '';

    const labels = () => currentBook()?.colour_labels || [];
    const fields = () => currentBook()?.scene_fields || [];
    const collections = () => currentBook()?.collections || [];

    function colourOf(labelId) {
      return labels().find(row => row.id === labelId)?.colour || '';
    }

    function labelName(labelId) {
      return labels().find(row => row.id === labelId)?.name || '';
    }

    function labelOptions(selected, none = 'No colour label') {
      const rows = labels();
      const known = !selected || rows.some(row => row.id === selected);
      return `<option value="">${escapeHtml(t(none))}</option>` + rows.map(row =>
        `<option value="${escapeHtml(row.id)}"${row.id === selected ? ' selected' : ''}>${escapeHtml(row.name)} · ${escapeHtml(t(COLOUR_NAMES[row.colour] || row.colour))}</option>`).join('')
        + (known ? '' : `<option value="${escapeHtml(selected)}" selected>${escapeHtml(t('Removed label'))}</option>`);
    }

    function colourOptions(selected) {
      return LABEL_COLOURS.map(colour =>
        `<option value="${colour}"${colour === selected ? ' selected' : ''}>${escapeHtml(t(COLOUR_NAMES[colour]))}</option>`).join('');
    }

    // ------------------------------------------------------------------
    // The chapter and scene forms in the Plan tab
    // ------------------------------------------------------------------

    function renderScenePlanning(scene) {
      const chapterSelect = el('manuscript-plan-colour');
      if (chapterSelect) {
        setHtml(chapterSelect, labelOptions(view.chapter?.colour || ''));
        chapterSelect.value = view.chapter?.colour || '';
        chapterSelect.disabled = !view.chapter;
      }
      const sceneSelect = el('manuscript-scene-colour');
      if (sceneSelect) {
        setHtml(sceneSelect, labelOptions(scene?.colour || ''));
        sceneSelect.value = scene?.colour || '';
        sceneSelect.disabled = !scene;
        sceneSelect.dataset.sceneId = scene?.id || '';
      }
      const box = el('manuscript-scene-custom');
      if (!box) return;
      const values = scene?.fields || {};
      // A field being typed in keeps its words while the list redraws.
      const typing = box.contains?.(deps.document?.activeElement) ? deps.document.activeElement.dataset.sceneField : '';
      // A field rated on a scale takes a whole number from 1 to 10.
      const input = row => (row.scale
        ? `<input type="number" min="1" max="10" step="1" inputmode="numeric" placeholder="1–10" title="${escapeHtml(t('Rate this scene from 1 to 10'))}"`
        : '<input type="text" maxlength="160"');
      setHtml(box, fields().map(row => `<label><span>${escapeHtml(row.name)}</span>${input(row)}
        data-scene-field="${escapeHtml(row.id)}" data-scene-id="${escapeHtml(scene?.id || '')}" value="${escapeHtml(values[row.id] || '')}"${scene ? '' : ' disabled'}></label>`).join(''));
      if (typing) box.querySelector?.(`[data-scene-field="${typing}"]`)?.focus?.();
    }

    function adoptChapterRow(result, file) {
      const row = (result?.book?.chapters || []).find(item => item.file === file);
      if (row && view.chapter?.chapter === file) {
        view.chapter.scenes = row.scenes || view.chapter.scenes;
        view.chapter.colour = row.colour || '';
      }
    }

    async function setChapterColour(value) {
      const chapter = view.chapter;
      if (!chapter || !view.bookId) return null;
      const result = await runCommand({ action: 'set_details', book: view.bookId, chapter: chapter.chapter, details: { colour: value } });
      adoptChapterRow(result, chapter.chapter);
      hub.render?.();
      if (view.outlineOpen) hub.renderOutline?.();
      return result;
    }

    async function setSceneDetails(sceneId, details) {
      const chapter = view.chapter;
      if (!chapter || !sceneId || !view.bookId) return null;
      const result = await runCommand({ action: 'set_scene', book: view.bookId, chapter: chapter.chapter, scene: sceneId, details });
      adoptChapterRow(result, chapter.chapter);
      hub.renderScenes?.();
      if (view.outlineOpen) hub.renderOutline?.();
      return result;
    }

    function sceneFieldValues(sceneId) {
      const box = el('manuscript-scene-custom');
      const values = {};
      box?.querySelectorAll?.('[data-scene-field]').forEach(input => {
        if (input.dataset.sceneId === sceneId && String(input.value || '').trim()) values[input.dataset.sceneField] = String(input.value);
      });
      // Values for a field the book no longer shows stay with the scene.
      const scene = (hub.scenes?.() || []).find(row => row.id === sceneId);
      for (const [key, value] of Object.entries(scene?.fields || {})) {
        if (!fields().some(row => row.id === key)) values[key] = value;
      }
      return values;
    }

    // ------------------------------------------------------------------
    // Labels and fields: the book's lists, edited on the Outline
    // ------------------------------------------------------------------

    function renderPlanningEditor() {
      const box = el('manuscript-planning-editor');
      if (!box) return;
      const book = currentBook();
      if (!book) { setHtml(box, `<p class="ms-outline-empty">${escapeHtml(t('Open a book to plan it.'))}</p>`); return; }
      const labelRows = labels().map(row => `<li data-planning-row="colour_labels" data-row-id="${escapeHtml(row.id)}">
          <span class="ms-colour-swatch" data-colour="${escapeHtml(row.colour)}" aria-hidden="true"></span>
          <input type="text" maxlength="60" value="${escapeHtml(row.name)}" data-planning-name aria-label="${escapeHtml(t('Label name'))}">
          <select data-planning-colour aria-label="${escapeHtml(t('Label colour'))}">${colourOptions(row.colour)}</select>
          <button type="button" class="btn btn-ghost btn-sm" data-planning-remove aria-label="${escapeHtml(t('Remove {name}', { name: row.name }))}">×</button>
        </li>`).join('');
      const fieldRows = fields().map(row => `<li data-planning-row="scene_fields" data-row-id="${escapeHtml(row.id)}">
          <input type="text" maxlength="60" value="${escapeHtml(row.name)}" data-planning-name aria-label="${escapeHtml(t('Field name'))}">
          <label class="ms-planning-scale" title="${escapeHtml(t('Each scene rates this from 1 to 10, and the Outline’s Ratings view draws it across the book'))}"><input type="checkbox" data-planning-scale${row.scale ? ' checked' : ''}> ${escapeHtml(t('1–10 scale'))}</label>
          <button type="button" class="btn btn-ghost btn-sm" data-planning-remove aria-label="${escapeHtml(t('Remove {name}', { name: row.name }))}">×</button>
        </li>`).join('');
      setHtml(box, `<section>
          <h4>${escapeHtml(t('Colour labels'))}</h4>
          <p class="side-note">${escapeHtml(t('Give chapters and scenes a coloured label in the Plan tab; the binder and the Outline show it.'))}</p>
          <ul class="ms-planning-list">${labelRows}</ul>
          <button type="button" class="btn btn-ghost btn-sm" data-planning-add="colour_labels">${escapeHtml(t('Add a label'))}</button>
        </section>
        <section>
          <h4>${escapeHtml(t('Scene fields'))}</h4>
          <p class="side-note">${escapeHtml(t('Your own details for every scene, such as Goal, Conflict or Stakes. Each scene fills them in the Plan tab.'))}</p>
          <p class="side-note">${escapeHtml(t('Tick 1–10 scale for a rating such as Tension or Humour: each scene scores it and the Outline’s Ratings view draws its rise and fall.'))}</p>
          <ul class="ms-planning-list">${fieldRows}</ul>
          <button type="button" class="btn btn-ghost btn-sm" data-planning-add="scene_fields">${escapeHtml(t('Add a field'))}</button>
        </section>`);
    }

    async function savePlanning(patch) {
      const book = currentBook();
      if (!book) return null;
      const result = await runCommand({ action: 'set_planning', book: book.id, planning: patch });
      if (!result) return null;
      renderPlanningEditor();
      renderOutlineFilters();
      hub.render?.();
      if (view.outlineOpen) hub.renderOutline?.();
      return result;
    }

    function editedList(kind, changeRow) {
      const rows = (currentBook()?.[kind] || []).map(row => ({ ...row }));
      return changeRow(rows);
    }

    function onEditorChange(event) {
      const item = event?.target?.closest?.('[data-planning-row]');
      if (!item) return;
      const kind = item.dataset.planningRow;
      const id = item.dataset.rowId;
      const name = item.querySelector('[data-planning-name]');
      const colour = item.querySelector('[data-planning-colour]');
      const scale = item.querySelector('[data-planning-scale]');
      savePlanning({ [kind]: editedList(kind, rows => rows.map(row => (row.id !== id ? row : {
        ...row, name: String(name?.value || '').trim() || row.name, ...(colour ? { colour: colour.value } : {}),
        ...(scale ? { scale: Boolean(scale.checked) } : {}),
      }))) });
    }

    async function onEditorClick(event) {
      const add = event?.target?.closest?.('[data-planning-add]');
      if (add) {
        const kind = add.dataset.planningAdd;
        const rows = currentBook()?.[kind] || [];
        const row = kind === 'colour_labels'
          ? { name: t('Label {number}', { number: rows.length + 1 }), colour: LABEL_COLOURS[rows.length % LABEL_COLOURS.length] }
          : { name: t('Field {number}', { number: rows.length + 1 }) };
        await savePlanning({ [kind]: [...rows, row] });
        const inputs = el('manuscript-planning-editor')?.querySelectorAll?.(`[data-planning-row="${kind}"] [data-planning-name]`);
        inputs?.[inputs.length - 1]?.select?.();
        return;
      }
      const remove = event?.target?.closest?.('[data-planning-remove]');
      if (remove) {
        const item = remove.closest('[data-planning-row]');
        const kind = item.dataset.planningRow;
        savePlanning({ [kind]: editedList(kind, rows => rows.filter(row => row.id !== item.dataset.rowId)) });
      }
    }

    // ------------------------------------------------------------------
    // The Outline's filter and saved collections
    // ------------------------------------------------------------------

    function renderOutlineFilters() {
      const owner = `${view.worldId || ''}/${view.bookId || ''}`;
      if (owner !== filterOwner) {
        filterOwner = owner;
        for (const key of FILTER_KEYS) filter[key] = '';
      }
      const box = el('manuscript-outline-filters');
      // Chapters, Plotlines and Timeline all show what the filter keeps.
      if (box) box.hidden = !view.outlineOpen;
      const text = el('manuscript-outline-filter-text');
      if (text && text.value !== filter.text) text.value = filter.text;
      const colour = el('manuscript-outline-filter-colour');
      if (colour) { setHtml(colour, labelOptions(filter.colour, 'Any colour label')); colour.value = filter.colour; }
      const status = el('manuscript-outline-filter-status');
      if (status && status.value !== filter.status) status.value = filter.status;
      const field = el('manuscript-outline-filter-field');
      if (field) {
        setHtml(field, `<option value="">${escapeHtml(t('Any field'))}</option>` + fields().map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join(''));
        field.value = filter.field;
      }
      const value = el('manuscript-outline-filter-value');
      if (value) { value.disabled = !filter.field; if (value.value !== filter.field_value) value.value = filter.field_value; }
      const saved = el('manuscript-outline-collection');
      if (saved) {
        const current = collections().find(row => FILTER_KEYS.every(key => String(row.filter?.[key] || '') === filter[key]));
        setHtml(saved, `<option value="">${escapeHtml(t('Saved collections'))}</option>` + collections().map(row =>
          `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join(''));
        saved.value = current && filtering(filter) ? current.id : '';
        const drop = el('manuscript-outline-collection-delete');
        if (drop) drop.disabled = !saved.value;
      }
      const keep = el('manuscript-outline-collection-save');
      if (keep) keep.disabled = !filtering(filter);
    }

    function setFilter(key, value) {
      filter[key] = String(value || '');
      if (key === 'field' && !filter.field) filter.field_value = '';
      renderOutlineFilters();
      hub.renderOutline?.();
    }

    function applyCollection(id) {
      const row = collections().find(item => item.id === id);
      for (const key of FILTER_KEYS) filter[key] = String(row?.filter?.[key] || '');
      renderOutlineFilters();
      hub.renderOutline?.();
    }

    async function saveCollection() {
      if (!filtering(filter)) return null;
      const name = await deps.requestTextInput?.({
        title: 'Name this collection',
        description: 'The Outline keeps this filter under its name, to show these scenes again in one choice.',
        initial: filter.text || labelName(filter.colour) || t('Collection {number}', { number: collections().length + 1 }),
        confirmLabel: 'Save collection',
      });
      if (!String(name || '').trim()) return null;
      const chosen = Object.fromEntries(FILTER_KEYS.filter(key => filter[key]).map(key => [key, filter[key]]));
      const result = await savePlanning({ collections: [...collections(), { name: String(name).trim(), filter: chosen }] });
      if (result) announceInteraction?.('completed', t('Collection saved'), String(name).trim());
      return result;
    }

    async function deleteCollection() {
      const id = el('manuscript-outline-collection')?.value;
      if (!id) return null;
      return savePlanning({ collections: collections().filter(row => row.id !== id) });
    }

    function outlineMatches(scene, chapter) {
      return matches(scene, chapter, filter);
    }

    function outlineFiltering() {
      return filtering(filter);
    }

    /* The custom fields a scene card shows, as chips under its head. */
    function sceneFieldChips(scene) {
      const values = scene?.fields || {};
      return fields().filter(row => values[row.id]).map(row =>
        `<span class="ms-scene-chip ms-scene-field"><span>${escapeHtml(row.name)}</span> ${escapeHtml(values[row.id])}</span>`).join('');
    }

    // ------------------------------------------------------------------
    // Character facts at the open chapter, in the World panel
    // ------------------------------------------------------------------

    function renderCharacterFacts() {
      const box = el('manuscript-side-facts');
      if (!box) return;
      const book = currentBook();
      const file = view.chapter?.chapter;
      if (!book || !file) { box.hidden = true; setHtml(box, ''); return; }
      box.hidden = false;
      const page = view.sidePage;
      const focus = page ? fold(page.title) : '';
      const all = factsAt(book, file);
      const shown = focus ? all.filter(row => fold(row.character) === focus) : all;
      const chapterTitle = row => book.chapters[row.at]?.title || '';
      const since = row => (row.here ? t('set in this chapter')
        : row.at < 0 ? t('from {book}', { book: row.book || '' }) : t('since {chapter}', { chapter: chapterTitle(row) }));
      const rows = shown.map(row => `<li>
          <span class="ms-fact-name">${escapeHtml(row.character)}</span>
          <span class="ms-fact-kind">${escapeHtml(row.fact)}</span>
          <strong>${escapeHtml(row.value)}</strong>
          <span class="ms-fact-since">${escapeHtml(since(row))}</span>
          ${row.here ? `<button type="button" class="btn btn-ghost btn-sm" data-fact-remove="${escapeHtml(row.id)}" aria-label="${escapeHtml(t('Remove {name}', { name: `${row.character} · ${row.fact}` }))}">×</button>` : ''}
        </li>`).join('');
      const typing = box.contains?.(deps.document?.activeElement);
      if (typing) return;
      setHtml(box, `<details class="ms-character-facts"${shown.length || focus ? ' open' : ''}>
          <summary>${escapeHtml(t('Character facts at this chapter'))}${all.length ? ` <span class="ms-fact-count">${all.length}</span>` : ''}</summary>
          ${rows ? `<ul class="ms-fact-list">${rows}</ul>` : `<p class="side-note">${escapeHtml(t('Age, title, allegiance: facts that change over the book. Set one here and it holds from this chapter until a later chapter changes it.'))}</p>`}
          <div class="ms-fact-form">
            <input type="text" id="manuscript-fact-character" maxlength="160" placeholder="${escapeHtml(t('Character'))}" aria-label="${escapeHtml(t('Character'))}" value="${escapeHtml(page?.title || '')}">
            <input type="text" id="manuscript-fact-kind" maxlength="60" placeholder="${escapeHtml(t('Fact, such as Age'))}" aria-label="${escapeHtml(t('Fact'))}" list="manuscript-fact-kinds">
            <input type="text" id="manuscript-fact-value" maxlength="160" placeholder="${escapeHtml(t('Value from this chapter'))}" aria-label="${escapeHtml(t('Value'))}">
            <datalist id="manuscript-fact-kinds">${[...new Set(['Age', 'Title', 'Allegiance', ...(book.character_facts || []).map(row => row.fact)])].map(name => `<option value="${escapeHtml(name)}">`).join('')}</datalist>
            <button type="button" class="btn btn-ghost btn-sm" id="manuscript-fact-add">${escapeHtml(t('Set from this chapter'))}</button>
          </div>
          ${seriesControl(book)}
        </details>`);
    }

    /* Which book this one follows in a series: its facts as it ends hold
       here from the first chapter until this book changes them. */
    function seriesControl(book) {
      const others = (view.manuscript?.books || []).filter(row => row.id !== book.id);
      if (!others.length) return '';
      const chosen = book.series_follows || '';
      return `<label class="ms-fact-series" title="${escapeHtml(t('The facts an earlier book of the series ends with hold here from the first chapter'))}"><span>${escapeHtml(t('Follows in the series'))}</span>
          <select id="manuscript-fact-series">
            <option value="">${escapeHtml(t('No earlier book'))}</option>
            ${others.map(row => `<option value="${escapeHtml(row.id)}"${row.id === chosen ? ' selected' : ''}>${escapeHtml(row.title)}</option>`).join('')}
          </select></label>`;
    }

    async function setSeriesFollows(id) {
      const result = await savePlanning({ series_follows: String(id || '') });
      renderCharacterFacts();
      return result;
    }

    async function addFact() {
      const book = currentBook();
      const file = view.chapter?.chapter;
      const character = String(el('manuscript-fact-character')?.value || '').trim();
      const fact = String(el('manuscript-fact-kind')?.value || '').trim();
      const value = String(el('manuscript-fact-value')?.value || '').trim();
      if (!book || !file || !character || !fact) {
        announceInteraction?.('unavailable', t('Fact not set'), t('Name the character and the fact.'));
        return null;
      }
      // One value per character, fact and chapter: setting it again replaces it.
      const rows = (book.character_facts || []).filter(row => !(row.from === file
        && fold(row.character) === fold(character) && fold(row.fact) === fold(fact)));
      const result = await savePlanning({ character_facts: [...rows, { character, fact, value, from: file }] });
      deps.document?.activeElement?.blur?.();
      renderCharacterFacts();
      return result;
    }

    async function removeFact(id) {
      const book = currentBook();
      if (!book) return null;
      const result = await savePlanning({ character_facts: (book.character_facts || []).filter(row => row.id !== id) });
      renderCharacterFacts();
      return result;
    }

    // ------------------------------------------------------------------
    // A character's arc, on their page in the World panel
    // ------------------------------------------------------------------

    function arcCharacter() {
      const dossier = view.sideDossier;
      const page = view.sidePage;
      if (dossier?.kind === 'characters') return dossier.name || page?.title || '';
      return page && /^codex\/characters\//.test(String(page.path || '')) ? page.title : '';
    }

    function kindOptions(selected = 'turn') {
      return ARC_KINDS.map(kind => `<option value="${kind}"${kind === selected ? ' selected' : ''}>${escapeHtml(t(ARC_KIND_NAMES[kind]))}</option>`).join('');
    }

    function renderCharacterArc() {
      const box = el('manuscript-side-arc');
      if (!box) return;
      const book = currentBook();
      const name = arcCharacter();
      if (!book || !name) { box.hidden = true; setHtml(box, ''); return; }
      if (box.contains?.(deps.document?.activeElement)) return;
      box.hidden = false;
      const row = arcRows(book).find(entry => fold(entry.name) === fold(name));
      const beats = row?.beats || [];
      const file = view.chapter?.chapter;
      const scenes = file ? (hub.scenes?.() || []) : [];
      const current = hub.selectedScene?.()?.id || '';
      const state = file ? arcStateAt(book, name, file) : null;
      const sceneName = beat => {
        const where = t('Chapter {number}', { number: beat.at + 1 });
        return beat.placed ? `${where} · ${t('Scene {number}', { number: beat.sceneIndex + 1 })}` : `${where} · ${t('no scene yet')}`;
      };
      const items = beats.map(beat => `<li data-arc-kind="${beat.kind}">
          <button type="button" class="ms-arc-open" data-arc-open="${escapeHtml(beat.chapter)}" data-arc-scene="${beat.placed ? beat.sceneIndex : ''}">
            <span class="ms-arc-kind">${escapeHtml(t(ARC_KIND_NAMES[beat.kind]))}</span> ${escapeHtml(beat.text)}
            <small>${escapeHtml(sceneName(beat))}</small></button>
          <button type="button" class="btn btn-ghost btn-sm" data-arc-remove="${escapeHtml(beat.id)}" aria-label="${escapeHtml(t('Remove {name}', { name: beat.text }))}">×</button>
        </li>`).join('');
      const sceneOptions = scenes.map((scene, index) => `<option value="${escapeHtml(scene.id)}"${scene.id === current ? ' selected' : ''}>${escapeHtml(t('Scene {number}', { number: index + 1 }))}${scene.title ? ` · ${escapeHtml(scene.title)}` : ''}</option>`).join('');
      setHtml(box, `<details class="ms-character-arc"${beats.length ? ' open' : ''}>
          <summary>${escapeHtml(t('Arc of {name}', { name }))}${beats.length ? ` <span class="ms-fact-count">${beats.length}</span>` : ''}</summary>
          ${state ? `<p class="ms-arc-now">${escapeHtml(t('At this chapter: {state}', { state: state.text }))}</p>` : ''}
          ${items ? `<ol class="ms-arc-list">${items}</ol>` : `<p class="side-note">${escapeHtml(t('What they want and need, their turning points and how they stand at a chapter, each tied to a scene. The Outline’s Arcs view lays every arc across the book.'))}</p>`}
          ${file ? `<div class="ms-fact-form ms-arc-form">
            <select id="manuscript-arc-kind" aria-label="${escapeHtml(t('Kind of beat'))}">${kindOptions()}</select>
            <input type="text" id="manuscript-arc-text" maxlength="300" placeholder="${escapeHtml(t('What happens to them'))}" aria-label="${escapeHtml(t('Beat'))}">
            <select id="manuscript-arc-scene" aria-label="${escapeHtml(t('Scene'))}"><option value="">${escapeHtml(t('No scene yet'))}</option>${sceneOptions}</select>
            <button type="button" class="btn btn-ghost btn-sm" id="manuscript-arc-add">${escapeHtml(t('Add to the arc here'))}</button>
          </div>` : `<p class="side-note">${escapeHtml(t('Open a chapter to add a beat there.'))}</p>`}
        </details>`);
    }

    async function addBeat() {
      const book = currentBook();
      const file = view.chapter?.chapter;
      const character = arcCharacter();
      const text = String(el('manuscript-arc-text')?.value || '').trim();
      if (!book || !file || !character || !text) {
        announceInteraction?.('unavailable', t('Beat not added'), t('Say what happens to them.'));
        return null;
      }
      const beat = { character, kind: String(el('manuscript-arc-kind')?.value || 'turn'), text,
        chapter: file, scene: String(el('manuscript-arc-scene')?.value || '') };
      const result = await savePlanning({ character_arcs: [...(book.character_arcs || []), beat] });
      deps.document?.activeElement?.blur?.();
      renderCharacterArc();
      return result;
    }

    async function removeBeat(id) {
      const book = currentBook();
      if (!book) return null;
      const result = await savePlanning({ character_arcs: (book.character_arcs || []).filter(row => row.id !== id) });
      renderCharacterArc();
      return result;
    }

    // ------------------------------------------------------------------
    // Wiring
    // ------------------------------------------------------------------

    function bind() {
      listen(el('manuscript-plan-colour'), 'change', event => { setChapterColour(event?.target?.value || ''); });
      listen(el('manuscript-scene-colour'), 'change', event => {
        setSceneDetails(event?.target?.dataset?.sceneId, { colour: event?.target?.value || '' });
      });
      listen(el('manuscript-scene-custom'), 'change', event => {
        const sceneId = event?.target?.dataset?.sceneId;
        if (sceneId) setSceneDetails(sceneId, { fields: sceneFieldValues(sceneId) });
      });
      const editor = el('manuscript-planning-editor');
      listen(editor, 'change', onEditorChange);
      listen(editor, 'click', event => { onEditorClick(event); });
      listen(el('manuscript-planning-menu'), 'toggle', () => { renderPlanningEditor(); });
      listen(el(ids.outlineBody), 'click', event => {
        const button = event?.target?.closest?.('[data-rating-export]');
        if (button) exportRatings(button.dataset.ratingExport);
      });
      listen(el('manuscript-outline-filter-text'), 'input', event => { setFilter('text', event?.target?.value); });
      listen(el('manuscript-outline-filter-colour'), 'change', event => { setFilter('colour', event?.target?.value); });
      listen(el('manuscript-outline-filter-status'), 'change', event => { setFilter('status', event?.target?.value); });
      listen(el('manuscript-outline-filter-field'), 'change', event => { setFilter('field', event?.target?.value); });
      listen(el('manuscript-outline-filter-value'), 'input', event => { setFilter('field_value', event?.target?.value); });
      listen(el('manuscript-outline-collection'), 'change', event => { applyCollection(event?.target?.value); });
      listen(el('manuscript-outline-collection-save'), 'click', () => { saveCollection(); });
      listen(el('manuscript-outline-collection-delete'), 'click', () => { deleteCollection(); });
      listen(el('manuscript-outline-filter-clear'), 'click', () => { applyCollection(''); });
      listen(el('manuscript-side-facts'), 'click', event => {
        if (event?.target?.closest?.('#manuscript-fact-add')) { addFact(); return; }
        const remove = event?.target?.closest?.('[data-fact-remove]');
        if (remove) removeFact(remove.dataset.factRemove);
      });
      listen(el('manuscript-side-facts'), 'change', event => {
        if (event?.target?.id === 'manuscript-fact-series') setSeriesFollows(event.target.value);
      });
      listen(el('manuscript-side-arc'), 'click', event => {
        if (event?.target?.closest?.('#manuscript-arc-add')) { addBeat(); return; }
        const remove = event?.target?.closest?.('[data-arc-remove]');
        if (remove) { removeBeat(remove.dataset.arcRemove); return; }
        const open = event?.target?.closest?.('[data-arc-open]');
        if (open) hub.openOutlineTarget?.(open.dataset.arcOpen, open.dataset.arcScene === '' ? null : open.dataset.arcScene);
      });
      listen(el('manuscript-side-arc'), 'keydown', event => {
        if (event?.key === 'Enter' && event.target?.id === 'manuscript-arc-text') { event.preventDefault?.(); addBeat(); }
      });
      listen(el('manuscript-side-facts'), 'keydown', event => {
        if (event?.key === 'Enter' && event.target?.closest?.('.ms-fact-form input')) { event.preventDefault?.(); addFact(); }
      });
    }

    /* The Threads mode of the Outline: a lane per thread across the
       chapters, a dot at each setup and payoff (each opens its words), and
       a line from the first setup to the last payoff. */
    function renderThreads() {
      const body = el(ids.outlineBody);
      const info = el(ids.outlineInfo);
      const book = currentBook();
      if (!body) return;
      if (!book) { setHtml(body, '<p class="ms-outline-empty" data-i18n="Open a book to outline it.">Open a book to outline it.</p>'); return; }
      const lanes = threadLanes(book, view.chapter ? { chapter: view.chapter.chapter, annotations: view.chapter.annotations } : null);
      const count = Math.max(1, book.chapters.length);
      if (info) info.textContent = `${book.title} · ${t('{count} threads', { count: lanes.length })}`;
      if (!lanes.length) {
        setHtml(body, '<p class="ms-outline-empty" data-i18n="No threads yet. Select the words that make a promise, add a comment, and mark it as the setup of a thread; mark the words that keep it as its payoff.">No threads yet. Select the words that make a promise, add a comment, and mark it as the setup of a thread; mark the words that keep it as its payoff.</p>');
        return;
      }
      const at = index => ((index + 0.5) / count) * 100;
      const states = { open: t('Never paid off'), early: t('Paid off before its setup'), kept: t('Set up and paid off') };
      const rows = lanes.map((lane, laneIndex) => {
        const indexes = lane.marks.map(mark => mark.index);
        const nameId = `ms-thread-name-${laneIndex}`;
        const from = at(Math.min(...indexes)), to = at(Math.max(...indexes));
        const dots = lane.marks.map(mark => {
          const label = mark.role === 'setup' ? t('Setup in {chapter}', { chapter: mark.title }) : t('Payoff in {chapter}', { chapter: mark.title });
          return `<button type="button" class="ms-thread-mark ms-thread-${mark.role}" style="left:${at(mark.index)}%" data-outline-chapter="${escapeHtml(mark.chapter)}" data-thread-note="${escapeHtml(mark.note)}" title="${escapeHtml(label)}" aria-label="${escapeHtml(label)}" aria-describedby="${nameId}"></button>`;
        }).join('');
        return `<li class="ms-thread-lane" data-thread-state="${lane.state}">
          <div class="ms-thread-name"><strong id="${nameId}">${escapeHtml(lane.name)}</strong><small>${escapeHtml(states[lane.state])}</small></div>
          <div class="ms-thread-track"><i class="ms-thread-span" style="left:${from}%;width:${Math.max(0, to - from)}%"></i>${dots}</div>
        </li>`;
      }).join('');
      const ruler = book.chapters.map((chapter, index) => `<span style="left:${at(index)}%" title="${escapeHtml(chapter.title || chapter.file)}">${index + 1}</span>`).join('');
      setHtml(body, `<p class="ms-timeline-lead" data-i18n="Each lane is a thread: filled dots are its setups, rings its payoffs. Checks report a setup never paid off, a payoff before its setup, and a long wait between them.">Each lane is a thread: filled dots are its setups, rings its payoffs. Checks report a setup never paid off, a payoff before its setup, and a long wait between them.</p>
        <div class="ms-thread-ruler" aria-hidden="true"><span class="ms-thread-ruler-label" data-i18n="Chapter">Chapter</span><div>${ruler}</div></div>
        <ol class="ms-thread-lanes">${rows}</ol>`);
    }

    /* The Arcs mode of the Outline: a row per character with beats, a
       column per chapter, each beat a card in its chapter's cell that
       opens its scene. A beat not yet placed in a scene is dashed. */
    function renderArcs() {
      const body = el(ids.outlineBody);
      const info = el(ids.outlineInfo);
      const book = currentBook();
      if (!body) return;
      if (!book) { setHtml(body, '<p class="ms-outline-empty" data-i18n="Open a book to outline it.">Open a book to outline it.</p>'); return; }
      const chapters = book.chapters.map(chapter => (view.chapter?.chapter === chapter.file && hub.scenes
        ? { ...chapter, scenes: hub.scenes() } : chapter));
      const rows = arcRows(book, chapters);
      const count = rows.reduce((sum, row) => sum + row.beats.length, 0);
      if (info) info.textContent = `${book.title} · ${t('{count} beats', { count })}`;
      if (!rows.length) {
        setHtml(body, `<p class="ms-outline-empty">${escapeHtml(t('No arcs yet. Open a character’s page in the World panel and add what they want, what they need and their turning points, each at its chapter.'))}</p>`);
        return;
      }
      // A chapter no arc has a beat in keeps its column, narrow, so the
      // book's order still reads while forty chapters fit far fewer screens.
      const used = new Set(rows.flatMap(row => row.beats.map(beat => beat.at)));
      const quiet = index => (used.has(index) || view.chapter?.chapter === chapters[index].file ? '' : ' class="ms-arc-quiet"');
      const head = chapters.map((chapter, index) => `<th scope="col"${quiet(index)} title="${escapeHtml(chapter.title || chapter.file)}">${index + 1}</th>`).join('');
      const lines = rows.map(row => {
        const cells = chapters.map((chapter, index) => {
          const beats = row.beats.filter(beat => beat.at === index).map(beat => {
            const label = `${t(ARC_KIND_NAMES[beat.kind])}: ${beat.text}`;
            const scene = beat.placed ? ` data-outline-scene="${beat.sceneIndex}"` : '';
            return `<button type="button" class="ms-arc-beat${beat.placed ? '' : ' ms-arc-unplaced'}" data-arc-kind="${beat.kind}" data-outline-chapter="${escapeHtml(chapter.file)}"${scene} title="${escapeHtml(beat.placed ? label : `${label} · ${t('no scene yet')}`)}"><span class="ms-arc-kind">${escapeHtml(t(ARC_KIND_NAMES[beat.kind]))}</span> ${escapeHtml(beat.text)}</button>`;
          }).join('');
          return `<td${quiet(index)}>${beats}</td>`;
        }).join('');
        return `<tr><th scope="row">${escapeHtml(row.name)}</th>${cells}</tr>`;
      }).join('');
      setHtml(body, `<p class="ms-timeline-lead">${escapeHtml(t('Each row is a character’s arc across the chapters: wants, needs, turning points and states. A dashed beat has no scene yet. Click a beat to open its scene.'))}</p>
        <div class="ms-arc-grid"><table><thead><tr><th scope="col">${escapeHtml(t('Character'))}</th>${head}</tr></thead><tbody>${lines}</tbody></table></div>`);
    }

    /* The Ratings mode of the Outline: each 1-10 scene field as a line
       across the book's scenes, a dot per rated scene (each opens its
       scene), with the chapters marked along the foot and the same
       ratings as a table beneath for the keyboard and screen readers. */
    function renderRatings() {
      const body = el(ids.outlineBody);
      const info = el(ids.outlineInfo);
      const book = currentBook();
      if (!body) return;
      if (!book) { setHtml(body, '<p class="ms-outline-empty" data-i18n="Open a book to outline it.">Open a book to outline it.</p>'); return; }
      const chapters = book.chapters.map(chapter => (view.chapter?.chapter === chapter.file && hub.scenes
        ? { ...chapter, scenes: hub.scenes() } : chapter));
      const keep = filtering(filter) ? (scene, chapter) => matches(scene, chapter, filter) : null;
      const model = ratingSeries({ ...book, chapters }, keep);
      const rated = model.series.reduce((sum, row) => sum + row.points.length, 0);
      if (info) info.textContent = `${book.title} · ${t('{count} ratings', { count: rated })}`;
      if (!model.series.length) {
        setHtml(body, `<p class="ms-outline-empty">${escapeHtml(t('No scene ratings yet. In Labels and fields, add a scene field such as Tension and tick 1–10 scale, then rate each scene in the Plan tab.'))}</p>`);
        return;
      }
      if (!model.scenes.length) {
        setHtml(body, `<p class="ms-outline-empty">${escapeHtml(keep ? t('No scenes match these filters. Clear the filters to see the book.') : t('Add text and scene breaks, then rate the scenes in the Plan tab.'))}</p>`);
        return;
      }
      const count = model.scenes.length;
      const left = 34, right = 12, top = 12, foot = 30;
      const width = Math.max(480, left + right + count * 28);
      const height = 220;
      const step = (width - left - right) / count;
      const x = at => left + (at + 0.5) * step;
      const y = value => top + ((10 - value) / 9) * (height - top - foot);
      const sceneName = scene => t('Chapter {number}, scene {scene}', { number: scene.chapterNumber, scene: scene.index + 1 })
        + (scene.title ? ` · ${scene.title}` : '');
      const grid = [1, 4, 7, 10].map(value => `<line class="ms-rating-grid" x1="${left}" x2="${width - right}" y1="${y(value)}" y2="${y(value)}"></line>
        <text class="ms-rating-axis" x="${left - 6}" y="${y(value) + 4}" text-anchor="end">${value}</text>`).join('');
      const ticks = model.starts.map(start => {
        const edge = (x(start.at) - step / 2).toFixed(1);
        return `<line class="ms-rating-chapter" x1="${edge}" x2="${edge}" y1="${top}" y2="${height - foot}"></line>
        <text class="ms-rating-axis" x="${x(start.at).toFixed(1)}" y="${height - foot + 16}" text-anchor="middle"><title>${escapeHtml(start.title)}</title>${start.number}</text>`;
      }).join('');
      const lines = model.series.map(row => {
        let path = '';
        let last = -2;
        for (const point of row.points) {
          path += `${point.at === last + 1 ? 'L' : 'M'}${x(point.at).toFixed(1)} ${y(point.value).toFixed(1)} `;
          last = point.at;
        }
        const dots = row.points.map(point => {
          const scene = model.scenes[point.at];
          return `<circle class="ms-rating-dot" data-colour="${row.colour}" cx="${x(point.at).toFixed(1)}" cy="${y(point.value).toFixed(1)}" r="4" data-outline-chapter="${escapeHtml(scene.chapter)}" data-outline-scene="${scene.index}"><title>${escapeHtml(`${row.name} ${point.value} · ${sceneName(scene)}`)}</title></circle>`;
        }).join('');
        return `<path class="ms-rating-line" data-colour="${row.colour}" d="${path.trim()}"></path>${dots}`;
      }).join('');
      const legend = model.series.map(row => `<li><span class="ms-rating-key" data-colour="${row.colour}" aria-hidden="true"></span>${escapeHtml(row.name)}</li>`).join('');
      const head = model.series.map(row => `<th scope="col">${escapeHtml(row.name)}</th>`).join('');
      const tableRows = model.scenes.map((scene, at) => `<tr><th scope="row"><button type="button" class="btn btn-ghost btn-sm" data-outline-chapter="${escapeHtml(scene.chapter)}" data-outline-scene="${scene.index}">${escapeHtml(sceneName(scene))}</button></th>${
        model.series.map(row => `<td>${row.points.find(point => point.at === at)?.value ?? ''}</td>`).join('')}</tr>`).join('');
      const summary = t('Scene ratings across {count} scenes', { count });
      setHtml(body, `<p class="ms-timeline-lead">${escapeHtml(t('Each line is a scene field rated from 1 to 10, scene by scene in reading order; a gap is a scene not rated yet. Click a dot to open its scene.'))}</p>
        <ul class="ms-rating-legend">${legend}</ul>
        <div class="ms-rating-chart"><svg viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" role="img" aria-label="${escapeHtml(summary)}">${grid}${ticks}${lines}
          <text class="ms-rating-axis" x="${left}" y="${height - 2}">${escapeHtml(t('Chapter'))}</text></svg></div>
        <details class="ms-rating-table"><summary>${escapeHtml(t('Ratings as a table'))}</summary>
          <table><thead><tr><th scope="col">${escapeHtml(t('Scene'))}</th>${head}</tr></thead><tbody>${tableRows}</tbody></table></details>
        <div class="ms-rating-export">
          <button type="button" class="btn btn-ghost btn-sm" data-rating-export="csv">${escapeHtml(t('Download CSV'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-rating-export="md">${escapeHtml(t('Download as Markdown'))}</button>
        </div>`);
    }

    /* The ratings the view shows (its filters too) as a file. */
    function exportRatings(kind) {
      const book = currentBook();
      if (!book) return;
      const chapters = book.chapters.map(chapter => (view.chapter?.chapter === chapter.file && hub.scenes
        ? { ...chapter, scenes: hub.scenes() } : chapter));
      const keep = filtering(filter) ? (scene, chapter) => matches(scene, chapter, filter) : null;
      const rows = ratingRows(ratingSeries({ ...book, chapters }, keep),
        { chapter: t('Chapter'), chapterTitle: t('Chapter title'), scene: t('Scene'), title: t('Title') });
      const title = t('{title} scene ratings', { title: book.title || '' });
      const Helpers = globalThis.AtlasHelpers;
      if (!Helpers?.saveBlob || !globalThis.Blob) return;
      const blob = kind === 'csv'
        ? new globalThis.Blob([ratingCsv(rows)], { type: 'text/csv' })
        : new globalThis.Blob([ratingMarkdown(rows, title)], { type: 'text/markdown' });
      Helpers.saveBlob(blob, `${Helpers.safeFilename(title)}.${kind === 'csv' ? 'csv' : 'md'}`, { document: globalThis.document });
    }

    const planning = {
      renderThreads, renderRatings, renderArcs, renderCharacterArc,
      colourOf, labelName, renderScenePlanning, renderPlanningEditor, renderOutlineFilters, outlineMatches,
      outlineFiltering, sceneFieldChips, renderCharacterFacts, savePlanning, setChapterColour, setSceneDetails,
      setSeriesFollows, dramatisText: () => dramatisText(currentBook()), bindPlanning: bind,
    };
    Object.assign(hub, planning);
    return planning;
  }

  return Object.freeze({ create, matches, filtering, factsAt, dramatisText, threadLanes, ratingSeries, ratingRows,
    ratingCsv, ratingMarkdown, arcRows,
    arcStateAt, ARC_KINDS, LABEL_COLOURS });
}));
