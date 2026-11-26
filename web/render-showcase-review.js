/* Six matched authoring briefs with retained, comparable quality evidence. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderShowcaseReview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const directionTools = typeof module !== 'undefined' && module.exports
    ? require('./render-art-directions.js') : globalThis.AtlasRenderArtDirections;
  const ids = ['continent', 'coastal-region', 'port-city', 'wilderness-camp', 'tavern', 'ruin'];
  const criteria = ['readability', 'coherence', 'usefulness'];
  const correctionAreaIds = ['composition', 'artwork', 'painting', 'lettering', 'isometric', 'table'];
  const clone = Helpers.cloneJson;

  function validateCatalog(value, layerIds = [], directionIds = directionTools.ids) {
    if (!Array.isArray(value) || value.length !== ids.length) throw Error(uiText('Showcase briefs are unavailable.'));
    const seen = new Set();
    return value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)
          || !ids.includes(raw.id) || seen.has(raw.id)
          || typeof raw.label !== 'string' || !raw.label
          || !['world', 'local'].includes(raw.context)
          || !directionIds.includes(raw.recommended_direction)
          || typeof raw.goal !== 'string' || !raw.goal
          || typeof raw.base !== 'string' || !raw.base
          || !Array.isArray(raw.layers) || !raw.layers.length
          || raw.layers.some(id => !layerIds.includes(id))
          || !Array.isArray(raw.checklist) || raw.checklist.length !== 3
          || raw.checklist.some(item => typeof item !== 'string' || !item)) {
        throw Error(uiText('Invalid showcase brief catalogue.'));
      }
      seen.add(raw.id);
      return clone(raw);
    });
  }

  function validateReview(value, briefs) {
    if (value == null) return null;
    const keys = ['brief', 'direction', 'notes', 'ratings', 'verdict', 'version'];
    if (value?.version === 2) keys.push('correction_area');
    if (!value || typeof value !== 'object' || Array.isArray(value)
        || Object.keys(value).sort().join('|') !== keys.sort().join('|')
        || ![1, 2].includes(value.version)) {
      throw Error(uiText('Invalid showcase review.'));
    }
    const briefIds = Array.isArray(briefs) ? briefs.map(item => item.id) : ids;
    if (!briefIds.includes(value.brief)) throw Error(uiText('Unknown showcase brief.'));
    if (!directionTools.ids.includes(value.direction)) throw Error(uiText('Unknown showcase art direction.'));
    if (!['ready', 'needs-work'].includes(value.verdict)) throw Error(uiText('Choose Ready or Needs work.'));
    if (!value.ratings || typeof value.ratings !== 'object' || Array.isArray(value.ratings)
        || Object.keys(value.ratings).sort().join('|') !== [...criteria].sort().join('|')) {
      throw Error(uiText('Score all three showcase criteria.'));
    }
    const ratings = {};
    for (const key of criteria) {
      const score = value.ratings[key];
      if (!Number.isInteger(score) || score < 1 || score > 5) throw Error(uiText('Showcase scores must be whole numbers from 1 to 5.'));
      ratings[key] = score;
    }
    if (typeof value.notes !== 'string' || !value.notes.trim() || value.notes.length > 1200
        || [...value.notes].some(character => character.charCodeAt(0) < 32 && !['\n', '\t'].includes(character))) {
      throw Error(uiText('Write a correction note of 1–1200 printable characters.'));
    }
    if (value.version === 2 && !correctionAreaIds.includes(value.correction_area)) {
      throw Error(uiText('Choose the main correction area for this map.'));
    }
    return {version: value.version, brief: value.brief, direction: value.direction,
      verdict: value.verdict, ratings, notes: value.notes.trim(),
      ...(value.version === 2 ? {correction_area: value.correction_area} : {})};
  }

  function compose(settings, brief, direction, catalog, restyleObjects = true) {
    if (!settings || !brief || !catalog) throw Error(uiText('Choose a showcase brief.'));
    const layerIds = catalog.layers.map(item => item.id);
    if (!brief.layers.every(id => layerIds.includes(id))) throw Error(uiText('This showcase uses unavailable layers.'));
    let result = clone(settings);
    result.base = brief.base;
    result.layers = [...brief.layers];
    result = directionTools.compose(result, direction, brief.context, restyleObjects);
    result.appearance.showcase_review = null;
    if (brief.context === 'local') {
      result.appearance.scene = {...result.appearance.scene, ...clone(brief.scene || {}), space: 'local'};
      if (brief.starter_light) {
        const lighting = result.appearance.lighting ||= {enabled: false, darkness: .45, shade: '#172033', lights: []};
        lighting.enabled = true;
        if (!lighting.lights.length) lighting.lights = [{...clone(brief.starter_light), id: `showcase-${brief.id}`}];
      }
    }
    return result;
  }

  function create({document: doc, studio, settings, apply, previewBlob, renderSettings,
                   message, isLocal, request, ownerId, ownerKind, URL: urls}) {
    const node = id => doc.getElementById(id);
    const listeners = [];
    const previewUrls = new Map();
    let chosenBrief = '';
    let chosenDirection = '';
    let renders = [];
    let alive = true;
    let compareVersion = 0;
    let cohortVersion = 0;
    let cohortOwner = '';
    function listen(id, event, handler) {
      const target = node(id); if (!target) return;
      target.addEventListener(event, handler); listeners.push([target, event, handler]);
    }
    function definitions() {
      return validateCatalog(studio.catalog?.showcase_briefs || [],
        (studio.catalog?.layers || []).map(item => item.id),
        (studio.catalog?.art_directions || []).map(item => item.id));
    }
    function correctionDefinitions() {
      const rows = studio.catalog?.showcase_correction_areas;
      if (!Array.isArray(rows) || rows.length !== correctionAreaIds.length
          || rows.some((item, index) => !item || item.id !== correctionAreaIds[index]
            || typeof item.label !== 'string' || !item.label
            || typeof item.note !== 'string' || !item.note)) {
        throw Error(uiText('Showcase correction choices are unavailable.'));
      }
      return rows;
    }
    function available() {
      const context = isLocal() ? 'local' : 'world';
      return definitions().filter(item => item.context === context);
    }
    function selectedBrief() {
      return available().find(item => item.id === node('render-showcase-brief')?.value);
    }
    function selectedDirection() {
      const id = chosenDirection || node('render-showcase-direction')?.value;
      return directionTools.validateCatalog(studio.catalog?.art_directions || [])
        .find(item => item.id === id);
    }
    function option(select, value, label) {
      const item = doc.createElement('option'); item.value = value; item.textContent = label; select.append(item);
    }
    function revokePreviews() {
      if (urls?.revokeObjectURL) for (const url of previewUrls.values()) urls.revokeObjectURL(url);
      previewUrls.clear();
      node('render-showcase-gallery')?.replaceChildren();
    }
    function briefStatus() {
      const brief = selectedBrief();
      if (!brief) return;
      const matches = renders.filter(item => item.showcase_review?.brief === brief.id);
      const current = studio.appearance?.showcase_review;
      const saved = node('render-showcase-saved');
      if (saved) saved.textContent = matches.length
        ? (matches.length === 1 ? uiText('1 retained {brief} output for this map.', {brief: brief.label}) : uiText('{count} retained {brief} outputs for this map.', {count: matches.length, brief: brief.label}))
          + ' ' + uiText(matches[0].showcase_review.verdict === 'ready' ? 'Latest: {direction}, ready.' : 'Latest: {direction}, needs work.', {direction: matches[0].showcase_review.direction})
        : uiText('No retained {brief} output for this map yet.', {brief: brief.label});
      if (current?.brief === brief.id) {
        node('render-showcase-verdict').value = current.verdict;
        node('render-showcase-notes').value = current.notes;
        for (const key of criteria) node(`render-showcase-${key}`).value = current.ratings[key];
        if (node('render-showcase-focus')) node('render-showcase-focus').value = current.correction_area || '';
        chosenDirection = current.direction;
        node('render-showcase-direction').value = chosenDirection;
      }
    }
    function cohortState(row) {
      if (row.state === 'ready') return `Ready${row.evidence ? ` · ${row.evidence.owner_name}` : ''}`;
      if (row.state === 'needs-work') return `Needs correction${row.evidence ? ` · ${row.evidence.owner_name}` : ''}`;
      return 'Not reviewed';
    }
    function renderCohort(data) {
      const progress = data.progress || {};
      const summary = node('render-showcase-cohort-summary');
      if (summary) summary.textContent = uiText(data.truncated ? '{scope}: {ready} of {total} ready · {fixes} need correction · {missing} missing · older evidence omitted at the library limit.' : '{scope}: {ready} of {total} ready · {fixes} need correction · {missing} missing.',
        {scope: data.scope?.name || uiText('This cohort'), ready: progress.ready || 0, total: progress.total || 6, fixes: progress.needs_work || 0, missing: progress.missing || 0});
      const host = node('render-showcase-cohort-list');
      if (host) {
        host.replaceChildren();
        const local = Boolean(isLocal());
        for (const row of data.briefs || []) {
          const item = doc.createElement('div');
          item.className = `render-showcase-cohort-item render-showcase-state-${row.state}`;
          const matchingContext = (row.context === 'local') === local;
          const title = doc.createElement(matchingContext ? 'button' : 'strong');
          if (matchingContext) {
            title.type = 'button'; title.className = 'btn btn-ghost btn-sm';
            title.dataset.showcaseBrief = row.id;
            title.title = uiText('Review {brief} on this map', {brief: row.label});
          }
          title.textContent = row.label;
          const state = doc.createElement('span'); state.textContent = cohortState(row);
          item.append(title, state); host.append(item);
        }
      }
      const next = node('render-showcase-next');
      if (next) {
        if (!data.next) next.textContent = uiText('Cohort complete: all six briefs have at least one retained Ready output.');
        else {
          const here = (data.next.context === 'local') === Boolean(isLocal());
          const action = data.next.state === 'missing' ? 'Create and review' : 'Correct and review again';
          const where = here ? 'in this workspace.' : data.next.context === 'local' ? 'in Scenes and encounter maps.' : 'in the linked World workspace.';
          next.textContent = uiText(`Next: ${action} {brief} ${where}`, {brief: data.next.label});
          if (data.next.evidence?.notes) next.textContent += ' ' + uiText('Retained note: {note}', {note: data.next.evidence.notes});
        }
      }
      const gap = node('render-showcase-gap');
      if (gap) {
        const first = data.ranked_corrections?.[0];
        const weak = data.weakest_criterion;
        gap.textContent = first
          ? (first.count === 1 ? uiText('Evidence priority: {area} (1 unfinished review).', {area: first.label}) : uiText('Evidence priority: {area} ({count} unfinished reviews).', {area: first.label, count: first.count}))
            + (weak ? ' ' + uiText('Weakest shared score: {criterion} {average}/5.', {criterion: weak.id, average: weak.average}) : '')
          : progress.ready === progress.total
            ? uiText('No unfinished correction area remains in the retained cohort.')
            : uiText('Choose a main correction area when retaining each review; CartoVox will rank the repeated gap here.');
      }
    }
    async function loadCohort(force = false) {
      const identifier = typeof ownerId === 'function' ? ownerId() : '';
      if (!identifier || typeof request !== 'function') return;
      const kind = typeof ownerKind === 'function' && ownerKind() === 'scene' ? 'scene' : 'world';
      const key = `${kind}:${identifier}`;
      if (!force && cohortOwner === key) return;
      cohortOwner = key;
      const version = ++cohortVersion;
      const summary = node('render-showcase-cohort-summary');
      if (summary) summary.textContent = uiText('Reading retained reviews across this showcase cohort…');
      try {
        const parameter = kind === 'scene' ? 'scene_id' : 'world_id';
        const response = await request(`/api/showcase-cohort?${parameter}=${encodeURIComponent(identifier)}`);
        const data = await response.json();
        if (!response.ok) throw Error(data.error || uiText('Showcase progress could not be read.'));
        if (alive && version === cohortVersion && cohortOwner === key) renderCohort(data);
      } catch (error) {
        if (alive && version === cohortVersion && summary) summary.textContent = `${error.message} ${uiText('Refresh progress to retry.')}`;
      }
    }
    function describe() {
      const brief = selectedBrief(); if (!brief) return;
      chosenBrief = brief.id;
      node('render-showcase-goal').textContent = brief.goal;
      const checklist = node('render-showcase-checklist'); checklist.replaceChildren();
      for (const text of brief.checklist) { const item = doc.createElement('li'); item.textContent = text; checklist.append(item); }
      const layers = brief.layers.map(id => studio.catalog.layers.find(item => item.id === id)?.label || id);
      node('render-showcase-scope').textContent = brief.context === 'local'
        ? uiText('Sets {canvas} scene proportions, {columns} {grid}-grid columns, {cell} {unit} per cell, and enables {layers}. Existing artwork, captions and lights stay editable; one starter light is added only when none exists.',
          {canvas: brief.scene.canvas, columns: brief.scene.columns, grid: brief.scene.grid, cell: brief.scene.cell_size, unit: brief.scene.unit, layers: layers.join(', ')})
        : uiText('Uses {base} starting style and enables {layers}. Saved geography, authored artwork, captions, textures and positions stay intact; unavailable saved-world ingredients are reported before export.', {base: brief.base, layers: layers.join(', ')});
      if (!chosenDirection) chosenDirection = brief.recommended_direction;
      node('render-showcase-direction').value = chosenDirection;
      node('render-showcase-recommendation').textContent = uiText('Suggested starting direction: {direction}. Compare all three before deciding.', {direction: studio.catalog.art_directions.find(item => item.id === brief.recommended_direction)?.label || brief.recommended_direction});
      briefStatus();
    }
    function describeFocus() {
      const selected = correctionDefinitions().find(
        item => item.id === node('render-showcase-focus')?.value);
      const help = node('render-showcase-focus-help');
      if (help) help.textContent = selected
        ? `${selected.note} ${uiText('CartoVox ranks this choice with unfinished reviews across the six-map cohort.')}`
        : uiText('Choose the one area that should drive the next editor improvement. The cohort ranks these choices across all six maps.');
    }
    function render() {
      const panel = node('render-showcase-review-panel');
      if (!panel || !studio.catalog) return;
      let briefs;
      try { briefs = available(); }
      catch (error) { panel.hidden = true; message(error.message); return; }
      panel.hidden = false;
      const select = node('render-showcase-brief');
      const previous = chosenBrief || studio.appearance?.showcase_review?.brief;
      select.replaceChildren();
      for (const brief of briefs) option(select, brief.id, brief.label);
      chosenBrief = briefs.some(item => item.id === previous) ? previous : briefs[0]?.id || '';
      select.value = chosenBrief;
      const direction = node('render-showcase-direction');
      const priorDirection = chosenDirection || studio.appearance?.showcase_review?.direction;
      direction.replaceChildren();
      for (const item of directionTools.validateCatalog(studio.catalog.art_directions)) option(direction, item.id, item.label);
      const brief = briefs.find(item => item.id === chosenBrief);
      chosenDirection = directionTools.ids.includes(priorDirection) ? priorDirection : brief?.recommended_direction || directionTools.ids[0];
      direction.value = chosenDirection;
      const focus = node('render-showcase-focus');
      if (focus) {
        const previousFocus = focus.value;
        focus.replaceChildren();
        option(focus, '', uiText('Choose the main area'));
        for (const item of correctionDefinitions()) option(focus, item.id, item.label);
        focus.value = correctionAreaIds.includes(previousFocus) ? previousFocus : '';
      }
      describe();
      describeFocus();
      loadCohort();
    }
    function proposal() {
      const brief = selectedBrief(), direction = selectedDirection();
      return compose(settings(), brief, direction, studio.catalog, node('render-showcase-objects').checked);
    }
    async function compare() {
      const button = node('btn-render-showcase-compare');
      const status = node('render-showcase-status');
      const brief = selectedBrief();
      if (!brief || typeof previewBlob !== 'function' || !urls?.createObjectURL) return;
      const version = ++compareVersion;
      const snapshot = settings();
      button.disabled = true; status.textContent = uiText('Drawing three comparable previews…'); revokePreviews();
      try {
        const gallery = node('render-showcase-gallery');
        for (const direction of directionTools.validateCatalog(studio.catalog.art_directions)) {
          const blob = await previewBlob(compose(snapshot, brief, direction, studio.catalog,
            node('render-showcase-objects').checked));
          if (!alive || version !== compareVersion) return;
          const url = urls.createObjectURL(blob); previewUrls.set(direction.id, url);
          const card = doc.createElement('label'); card.className = 'render-showcase-card';
          const image = doc.createElement('img'); image.src = url;
          image.alt = uiText('{brief} preview in {direction}', { brief: brief.label, direction: direction.label });
          const choice = doc.createElement('input'); choice.type = 'radio'; choice.name = 'render-showcase-preview';
          choice.value = direction.id; choice.checked = direction.id === chosenDirection;
          const title = doc.createElement('strong'); title.textContent = direction.label;
          const note = doc.createElement('span'); note.textContent = direction.note;
          card.append(image, choice, title, note); gallery.append(card);
        }
        status.textContent = uiText('Three temporary previews use the same content, brief and layers. Choose one below, score it, then retain the review.');
      } catch (error) {
        if (alive && version === compareVersion) status.textContent = error.message;
      } finally { if (alive && version === compareVersion) button.disabled = false; }
    }
    function applyBrief() {
      try {
        const brief = selectedBrief();
        apply(proposal(), `apply ${brief.label.toLowerCase()} brief`);
        message(uiText('{brief} setup applied. Undo restores the previous composition.', {brief: brief.label}));
      } catch (error) { message(error.message); }
    }
    async function retain() {
      const button = node('btn-render-showcase-retain');
      try {
        const brief = selectedBrief();
        const review = validateReview({version: 2, brief: brief.id,
          direction: selectedDirection().id,
          verdict: node('render-showcase-verdict').value,
          ratings: Object.fromEntries(criteria.map(key => [key, Number(node(`render-showcase-${key}`).value)])),
          correction_area: node('render-showcase-focus').value,
          notes: node('render-showcase-notes').value}, definitions());
        const value = proposal(); value.appearance.showcase_review = review;
        button.disabled = true;
        apply(value, `retain ${brief.label.toLowerCase()} review`);
        // The bundle's own progress line takes over once it has started.
        await Helpers.trackWork(() => renderSettings(value),
          {control: button, working: 'Starting the bundle…', notice: false}, doc);
        node('render-showcase-status').textContent = uiText('Review saved with the map. The retained render bundle is being created; its manifest includes the scores and correction note.');
      } catch (error) { message(error.message); }
      finally { if (alive) button.disabled = false; }
    }
    function init() {
      alive = true;
      listen('render-showcase-brief', 'change', () => {
        chosenDirection = selectedBrief()?.recommended_direction || '';
        node('render-showcase-notes').value = '';
        node('render-showcase-focus').value = '';
        revokePreviews(); describe();
      });
      listen('render-showcase-direction', 'change', event => {
        chosenDirection = event.target.value;
        const choice = node('render-showcase-gallery')?.querySelector?.(`input[value="${chosenDirection}"]`);
        if (choice) choice.checked = true;
      });
      listen('render-showcase-gallery', 'change', event => {
        const choice = event.target.closest?.('input[type="radio"]');
        if (!choice) return; chosenDirection = choice.value; node('render-showcase-direction').value = chosenDirection;
      });
      listen('btn-render-showcase-compare', 'click', compare);
      listen('btn-render-showcase-apply', 'click', applyBrief);
      listen('btn-render-showcase-retain', 'click', retain);
      listen('render-showcase-focus', 'change', describeFocus);
      listen('btn-render-showcase-refresh', 'click', () => loadCohort(true));
      listen('render-showcase-cohort-list', 'click', event => {
        const button = event.target.closest?.('[data-showcase-brief]');
        if (!button || !available().some(item => item.id === button.dataset.showcaseBrief)) return;
        chosenBrief = button.dataset.showcaseBrief;
        node('render-showcase-brief').value = chosenBrief;
        chosenDirection = selectedBrief()?.recommended_direction || '';
        node('render-showcase-notes').value = '';
        node('render-showcase-focus').value = '';
        revokePreviews(); describe();
      });
    }
    return {init, render, compose, setRenders(value) { renders = Array.isArray(value) ? value : []; briefStatus(); loadCohort(true); },
      dispose() { alive = false; compareVersion += 1; cohortVersion += 1; revokePreviews(); listeners.splice(0).forEach(([target, event, handler]) => target.removeEventListener(event, handler)); }};
  }
  return {ids, criteria, correctionAreaIds, validateCatalog, validateReview, compose, create};
}));
