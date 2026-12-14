/* The war animator: a campaign's war told on its map, played and exported.

   A war is its sides (a realm's colour each, or one chosen), its units
   (copies of the saved regiments and fleets, or new forces) with the dated
   places each stands at, the shapes that change over time -- frontlines,
   sieges, supply lines, blockades, territory -- and the campaign's kept
   battles it takes in. The server reads it for playing
   (world/campaign_war.py, POST campaign-war): each unit's legs routed along
   the world's roads and sea lanes with the day it arrives, what cannot be
   done in time, the battles' losses and each side's strength.

   The stage plays it with web/war-timeline.js -- the map cropped to the
   war's theatre, a scrubber and Play -- and Export draws the same frames at
   1080p (720p for a GIF) and sends them one at a time to the animation job
   (POST /api/animations kind "war", /api/animations/frame), which encodes
   them as they come (world/animation_exports.py), so only a few frames are
   ever held. Stop ends the drawing and the job.

   Every edit is kept in the campaign (the save_war command) a moment after
   it is made. Like the battle simulator it takes the map's place in the
   campaign stage while it is open. */
(function attachAtlasCampaignWar(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCampaignWar = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function campaignWarModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;
  const count = value => (globalThis.AtlasFormatting?.localeString
    ?? (number => number.toLocaleString('en')))(Math.round(Number(value) || 0), {}, 'en');
  const clone = value => JSON.parse(JSON.stringify(value));
  const timeline = () => globalThis.AtlasWarTimeline;

  const ARMY = [['infantry', 'Foot'], ['archers', 'Archers'], ['cavalry', 'Horse'], ['siege', 'Siege crews']];
  const FLEET = [['warships', 'Warships'], ['transports', 'Transports'], ['crew', 'Crew'], ['marines', 'Marines']];
  const SHAPES = [['frontline', 'Frontline'], ['siege', 'Siege'], ['supply', 'Supply line'],
    ['blockade', 'Blockade'], ['territory', 'Territory']];
  /* world/animation_exports.py WAR_SIZES and WAR_FPS. */
  const FORMATS = [
    {value: 'mp4', label: 'MP4 video, 1080p', width: 1920, height: 1080, rates: [24, 30]},
    {value: 'webm', label: 'WebM video, 1080p', width: 1920, height: 1080, rates: [24, 30]},
    {value: 'gif', label: 'GIF, 720p', width: 1280, height: 720, rates: [10, 12, 15]},
  ];
  const SPEEDS = [1, 2, 5, 10, 30];
  const SAVE_DELAY_MS = 700, PLAN_DELAY_MS = 350, STATUS_POLL_MS = 600;
  /* How near a click must land to a settlement, in stage pixels, to be it. */
  const SNAP_PX = 16;

  function blankWar(day = 0) {
    return {id: '', title: '', subtitle: '', title_card: true, start_day: null, end_day: null,
      sides: [{id: 'side_1', name: '', realm: '', colour: ''}, {id: 'side_2', name: '', realm: '', colour: ''}],
      units: [], shapes: [], battles: [], day};
  }

  const newId = prefix => `${prefix}_${Math.random().toString(16).slice(2, 14).padEnd(12, '0')}`;

  function create({document: doc, state, campaign, escapeHtml, requestConfirmation, fetch: request}) {
    const node = id => doc.getElementById(id);
    const win = doc.defaultView || globalThis;
    let mounted = false, opener = null, forWorld = null;
    let draft = null, plan = null, planAsked = '', day = 0, playing = null, speed = 5;
    let pick = null, saveTimer = null, planTimer = null, running = null, downloadUrl = '';
    let image = null, imageSrc = '', wholeMap = false, pendingRender = false;
    const active = () => campaign.active();
    const playerMode = () => Boolean(state.campaignPlayerMode);
    const isOpen = () => Boolean(node('campaign-war') && !node('campaign-war').classList.contains('hidden'));
    const sources = () => state.campaignData?.worldId === state.activeWorldId
      ? (state.campaignData.military_sources || []) : [];
    const realms = () => state.campaignData?.realms || [];
    const project = (lon, lat) => globalThis.AtlasMapAnnotations?.projectWorld?.(lon, lat)
      || {x: (lon + 180) / 360 * 1000, y: (90 - lat) / 180 * 500};
    const unproject = (x, y) => (globalThis.AtlasCampaignTable?.unproject
      || ((px, py) => [px / 1000 * 360 - 180, 90 - py / 500 * 180]))(x, y);

    function status(text, isError = false) {
      const line = node('campaign-war-status');
      if (!line) return;
      line.textContent = text || '';
      line.classList.toggle('is-error', Boolean(isError));
    }

    function mount() {
      if (mounted || !node('campaign-war') || !node('campaign-war-open')) return;
      mounted = true;
      wire();
    }

    // ------------------------------------------------------------ opening

    function setOpen(next, {focus = true} = {}) {
      const panel = node('campaign-war');
      if (!panel) return;
      if (next && !isOpen()) {
        opener = doc.activeElement;
        // One of the board, the simulator and the animator has the stage at a time.
        if (node('campaign-board') && !node('campaign-board').classList.contains('hidden')) node('campaign-board-close')?.click();
        if (node('campaign-battle') && !node('campaign-battle').classList.contains('hidden')) node('campaign-battle-close')?.click();
      }
      panel.classList.toggle('hidden', !next);
      node('campaign-workspace')?.classList.toggle('campaign-war-open', Boolean(next));
      node('campaign-war-open')?.setAttribute('aria-expanded', String(Boolean(next)));
      if (!next) {
        stopPlaying();
        cancelPick();
        flushSave();
        if (focus) (opener?.isConnected ? opener : node('campaign-war-open'))?.focus?.();
        opener = null;
        return;
      }
      const here = `${state.activeWorldId}/${active()?.id}`;
      if (forWorld !== here) {
        forWorld = here;
        const wars = active()?.wars || [];
        select(wars.length ? wars[wars.length - 1].id : '');
      }
      loadImage();
      renderEditor();
      drawStage();
      if (focus) node('campaign-war-heading')?.focus?.();
    }

    function select(warId) {
      flushSave();
      stopPlaying();
      cancelPick();
      const saved = (active()?.wars || []).find(row => row.id === warId);
      draft = saved ? clone(saved) : null;
      plan = null;
      planAsked = '';
      day = draft?.start_day ?? active()?.clock?.day ?? 0;
      if (draft) refreshPlan({now: true});
    }

    function loadImage() {
      const src = node('campaign-map-image')?.currentSrc || node('campaign-map-image')?.getAttribute('src') || '';
      if (!src || src === imageSrc) return;
      imageSrc = src;
      const picture = new win.Image();
      picture.onload = () => { if (imageSrc === src) { image = picture; drawStage(); } };
      picture.src = src;
    }

    /* The picture an export draws on. The campaign's map on screen is
       sized for its frame (a Sketch world's is a few hundred pixels across),
       so a 1080p frame magnified it into blur. A map the saved world can
       redraw denser (world/map_catalog.py, the scaled-map route) is drawn
       again at the density the export's frame asks for; any other map, or
       one that will not load, is the picture already shown. */
    async function exportPicture(width, view) {
      const base = image;
      if (!base?.naturalWidth || !imageSrc) return base;
      const shown = (state.mapCatalog || []).find(row => row.id === node('campaign-player-map')?.value);
      const capability = shown?.resolution;
      const scales = (capability?.supported_scales || []).map(Number).filter(Number.isInteger).sort((a, b) => a - b);
      const density = win.AtlasMapDensity || globalThis.AtlasMapDensity;
      if (!capability?.endpoint || !scales.length || !density?.scaledUrl) return base;
      let current = 1;
      try { current = Number(new win.URL(imageSrc, 'http://atlas.local').searchParams.get('scale')) || 1; } catch (_error) { current = 1; }
      const scale = exportScale({have: base.naturalWidth, current, width, plateShare: view.w / 1000, scales});
      if (scale <= current) return base;
      const url = density.scaledUrl(capability.endpoint, capability.view || shown.id, scale, null, imageSrc);
      if (!url) return base;
      return new Promise(resolve => {
        const picture = new win.Image();
        picture.onload = () => resolve(picture.naturalWidth > base.naturalWidth ? picture : base);
        picture.onerror = () => resolve(base);
        picture.src = url;
      });
    }

    // ------------------------------------------------------------ saving and reading

    const writes = new Set();
    let failedDraft = null;
    win.CartoVoxClose?.watch('war', () => (saveTimer || writes.size || (draft && failedDraft === draft))
      && 'War plan in Campaign', async () => {
      if (saveTimer) flushSave();
      else if (draft && failedDraft === draft && !writes.size) await save();
      await Promise.all([...writes]);
    });

    function scheduleSave() {
      if (!draft) return;
      win.clearTimeout(saveTimer);
      saveTimer = win.setTimeout(save, SAVE_DELAY_MS);
      schedulePlan();
    }

    function flushSave() {
      if (saveTimer) { win.clearTimeout(saveTimer); saveTimer = null; save(); }
    }

    async function save() {
      saveTimer = null;
      const current = active();
      if (!draft || !current || playerMode()) return;
      const source = draft, sent = clone(source);
      delete sent.day;
      const task = campaign.command({campaign_id: current.id, action: 'save_war', war: sent}, {render: false});
      writes.add(task);
      try {
        const result = await task;
        if (result?.war_id && !source.id) source.id = result.war_id;
        if (failedDraft === source) failedDraft = null;
        renderWarPicker();
      } catch (error) {
        failedDraft = source;
        status(error.message, true);
      } finally { writes.delete(task); }
    }

    function schedulePlan() {
      win.clearTimeout(planTimer);
      planTimer = win.setTimeout(() => refreshPlan(), PLAN_DELAY_MS);
    }

    /* Read the war for playing: its routed legs, warnings, battles, dates. */
    async function refreshPlan({now = false} = {}) {
      if (!draft) return null;
      if (now) win.clearTimeout(planTimer);
      const body = JSON.stringify({campaign_id: active()?.id, war: {...draft, id: draft.id || 'war_draft'}});
      if (plan && body === planAsked) return plan;
      planAsked = body;
      const worldId = state.activeWorldId;
      node('campaign-war-stage')?.setAttribute('aria-busy', 'true');
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/campaign-war`, {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body,
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('The war could not be read.'));
        if (planAsked !== body || state.activeWorldId !== worldId) return plan;
        plan = result;
        day = Math.max(plan.start_day, Math.min(plan.end_day, day));
        renderEditor();
        drawStage();
        return plan;
      } catch (error) {
        status(error.message, true);
        return null;
      } finally {
        node('campaign-war-stage')?.removeAttribute('aria-busy');
      }
    }

    // ------------------------------------------------------------ the editor

    const options = (rows, chosen) => rows.map(([value, label]) =>
      `<option value="${escapeHtml(value)}"${value === chosen ? ' selected' : ''}>${escapeHtml(label)}</option>`).join('');
    const sideOptions = chosen => options((draft?.sides || []).map(side => [side.id, side.name || t('Unnamed side')]), chosen);
    const dateOf = value => {
      const row = (plan?.dates || []).find(item => item.day === value);
      return row ? say(row.i18n?.label, row.label) : '';
    };
    const dayInput = (attrs, value, label) => `<label class="campaign-war-day"><span>${escapeHtml(label)}</span>
      <input type="number" min="1" step="1" inputmode="numeric" ${attrs} value="${value == null ? '' : Number(value) + 1}"></label>`;

    function renderWarPicker() {
      const select = node('campaign-war-select');
      if (!select) return;
      const wars = active()?.wars || [];
      const rows = wars.map(row => [row.id, (row.id === draft?.id ? draft.title : row.title) || t('Untitled war')]);
      if (draft && !draft.id) rows.push(['', draft.title || t('Untitled war')]);
      select.innerHTML = rows.length ? options(rows, draft?.id ?? '') : `<option value="">${escapeHtml(t('No wars yet'))}</option>`;
      select.disabled = !rows.length;
      node('campaign-war-delete').disabled = !draft;
    }

    function sideColour(side) {
      return side.colour || plan?.sides?.find(row => row.id === side.id)?.colour || '#888888';
    }

    /* The plan names the colour of every side the author has not painted.
       It arrives while New war has the title focused, when the editor holds
       its full redraw until the author leaves the field; the swatches still
       take their colours then, so they never sit grey beside a legend that
       is already red and blue. */
    function syncSideColours() {
      if (!draft) return;
      node('campaign-war-editor')?.querySelectorAll('input[type="color"][data-side-field="colour"]').forEach(input => {
        const side = draft.sides[Number(input.dataset.side)];
        if (side && doc.activeElement !== input) input.value = sideColour(side);
      });
    }

    function sidesMarkup() {
      const realmRows = [['', t('No realm')], ...realms().map(row => [row.key, row.name])];
      return draft.sides.map((side, index) => {
        const colour = sideColour(side);
        return `<li class="campaign-war-row">
          <input data-side-field="name" data-side="${index}" maxlength="80" value="${escapeHtml(side.name)}"
                 placeholder="${escapeHtml(t('Side {number}', {number: index + 1}))}" aria-label="${escapeHtml(t('Side {number} name', {number: index + 1}))}">
          <select data-side-field="realm" data-side="${index}" aria-label="${escapeHtml(t('Realm of side {number}', {number: index + 1}))}">${options(realmRows, side.realm)}</select>
          <input type="color" data-side-field="colour" data-side="${index}" value="${escapeHtml(colour)}" aria-label="${escapeHtml(t('Colour of side {number}', {number: index + 1}))}">
          ${draft.sides.length > 2 ? `<button type="button" class="icon-btn" data-side-remove="${index}" aria-label="${escapeHtml(t('Remove side {number}', {number: index + 1}))}">×</button>` : ''}
        </li>`;
      }).join('');
    }

    function legNote(unit, index) {
      const leg = plan?.units?.find(row => row.id === unit.id)?.legs?.[index - 1];
      if (!leg) return '';
      const arrival = say(leg.i18n?.arrival_label, leg.arrival_label);
      const way = leg.routed ? '' : ` · ${t('drawn straight')}`;
      return `<small class="${leg.late ? 'is-late' : ''}">${escapeHtml(leg.late
        ? t('Too late: arrives on {date}', {date: arrival}) : t('Arrives on {date}', {date: arrival}))}${escapeHtml(way)}</small>`;
    }

    function unitsMarkup() {
      return draft.units.map((unit, u) => {
        const people = unit.kind === 'fleet' ? Number(unit.units.crew || 0) + Number(unit.units.marines || 0)
          : ARMY.reduce((sum, [key]) => sum + Number(unit.units[key] || 0), 0);
        const frames = unit.keyframes.map((frame, f) => `<li class="campaign-war-frame">
            ${dayInput(`data-frame-day="${u}:${f}"`, frame.day, t('Day'))}
            <span class="campaign-war-frame-place"><strong>${escapeHtml(frame.name || t('Open ground'))}</strong>
              <small>${escapeHtml(dateOf(frame.day))}</small>${legNote(unit, f)}</span>
            <button type="button" class="btn btn-ghost btn-sm" data-frame-pick="${u}:${f}">${escapeHtml(t('Move'))}</button>
            <button type="button" class="icon-btn" data-frame-remove="${u}:${f}" aria-label="${escapeHtml(t('Remove this dated place'))}">×</button>
          </li>`).join('');
        return `<li class="campaign-war-unit">
          <div class="campaign-war-row">
            <input data-unit-field="name" data-unit="${u}" maxlength="120" value="${escapeHtml(unit.name)}" aria-label="${escapeHtml(t('Unit name'))}">
            <select data-unit-field="side_id" data-unit="${u}" aria-label="${escapeHtml(t('Side of {name}', {name: unit.name}))}">${sideOptions(unit.side_id)}</select>
            <label class="campaign-war-strength"><span>${escapeHtml(unit.kind === 'fleet' ? t('Crew and marines') : t('Troops'))}</span>
              <input type="number" min="0" step="1" data-unit-strength="${u}" value="${people}"></label>
            <button type="button" class="icon-btn" data-unit-remove="${u}" aria-label="${escapeHtml(t('Remove {name}', {name: unit.name}))}">×</button>
          </div>
          <ol class="campaign-war-frames">${frames || `<li class="campaign-war-none">${escapeHtml(t('No dated places yet.'))}</li>`}</ol>
          <button type="button" class="btn btn-ghost btn-sm" data-frame-add="${u}">${escapeHtml(t('Add a dated place on the map'))}</button>
        </li>`;
      }).join('') || `<li class="campaign-war-none">${escapeHtml(t('No units yet. Add a saved regiment or fleet, or a new force.'))}</li>`;
    }

    function shapeTitle(shape) {
      const kind = t(SHAPES.find(row => row[0] === shape.kind)?.[1] || shape.kind);
      if (shape.kind === 'siege') return `${kind}: ${shape.place?.name || t('Open ground')}`;
      if (shape.kind === 'supply') return `${kind}: ${shape.from?.name || '?'} → ${shape.to?.name || '?'}`;
      return shape.label ? `${kind}: ${shape.label}` : kind;
    }

    function shapesMarkup() {
      return draft.shapes.map((shape, s) => {
        const side = shape.kind === 'territory'
          ? `<select data-shape-field="realm" data-shape="${s}" aria-label="${escapeHtml(t('Realm that holds it'))}">${options([['', t('No one')], ...realms().map(row => [row.key, row.name])], shape.realm || '')}</select>`
          : `<select data-shape-field="side_id" data-shape="${s}" aria-label="${escapeHtml(t('Side'))}">${sideOptions(shape.side_id)}</select>`;
        let body = '';
        if (shape.kind === 'frontline') {
          body = `<ol class="campaign-war-frames">${shape.versions.map((version, v) => `<li class="campaign-war-frame">
              ${dayInput(`data-version-day="${s}:${v}"`, version.day, t('Day'))}
              <span class="campaign-war-frame-place"><small>${escapeHtml(t('{count} points', {count: version.points.length}))} · ${escapeHtml(dateOf(version.day))}</small></span>
              <button type="button" class="btn btn-ghost btn-sm" data-version-redraw="${s}:${v}">${escapeHtml(t('Redraw'))}</button>
              ${shape.versions.length > 1 ? `<button type="button" class="icon-btn" data-version-remove="${s}:${v}" aria-label="${escapeHtml(t('Remove this dated line'))}">×</button>` : ''}
            </li>`).join('')}</ol>
            <button type="button" class="btn btn-ghost btn-sm" data-version-add="${s}">${escapeHtml(t('Draw the line on another day'))}</button>`;
        } else {
          body = `<div class="campaign-war-row">${dayInput(`data-shape-day="${s}:from_day"`, shape.from_day, t('From day'))}
            ${dayInput(`data-shape-day="${s}:until_day"`, shape.until_day, t('Until day'))}
            ${shape.kind === 'supply' ? `<select data-shape-field="mode" data-shape="${s}" aria-label="${escapeHtml(t('Way of travel'))}">${options([['march', t('By road')], ['ship', t('By sea')]], shape.mode)}</select>` : ''}</div>`;
        }
        return `<li class="campaign-war-unit">
          <div class="campaign-war-row"><strong class="campaign-war-shape-title">${escapeHtml(shapeTitle(shape))}</strong>${side}
            <input data-shape-field="label" data-shape="${s}" maxlength="120" value="${escapeHtml(shape.label || '')}" placeholder="${escapeHtml(t('Label'))}" aria-label="${escapeHtml(t('Label'))}">
            <button type="button" class="icon-btn" data-shape-remove="${s}" aria-label="${escapeHtml(t('Remove this shape'))}">×</button></div>
          ${body}</li>`;
      }).join('') || `<li class="campaign-war-none">${escapeHtml(t('No shapes yet.'))}</li>`;
    }

    function battlesMarkup() {
      const kept = active()?.battles || [];
      if (!kept.length) return `<li class="campaign-war-none">${escapeHtml(t('No battles kept yet. Fight one in the Battle simulator and keep it in the log.'))}</li>`;
      const chosen = new Set(draft.battles.map(row => row.battle_id));
      return kept.map(row => {
        const losses = (row.result?.sides || []).map(side => t('{side} loses {count}', {side: side.name, count: count(side.lost_people)})).join(' · ');
        return `<li><label class="campaign-war-check"><input type="checkbox" data-battle-toggle="${escapeHtml(row.id)}"${chosen.has(row.id) ? ' checked' : ''}>
          <span><strong>${escapeHtml(say(row.i18n?.title, row.title))}</strong>
          <small>${escapeHtml(row.date_label || t('Day {day}', {day: row.day + 1}))} · ${escapeHtml(losses)}</small></span></label></li>`;
      }).join('');
    }

    function warningsMarkup() {
      const rows = plan?.warnings || [];
      return rows.map(row => `<li class="is-warning">${escapeHtml(say(row.i18n?.text, row.text))}</li>`).join('');
    }

    function exportMarkup() {
      const format = node('campaign-war-format')?.value || 'mp4';
      const rates = FORMATS.find(row => row.value === format).rates;
      return `<div class="campaign-war-row">
          <label class="travel-field"><span>${escapeHtml(t('Format'))}</span><select id="campaign-war-format">${options(FORMATS.map(row => [row.value, t(row.label)]), format)}</select></label>
          <label class="travel-field"><span>${escapeHtml(t('Length in seconds'))}</span><input id="campaign-war-seconds" type="number" min="3" max="180" step="1" value="${escapeHtml(node('campaign-war-seconds')?.value || '20')}"></label>
          <label class="travel-field"><span>${escapeHtml(t('Frame rate'))}</span><select id="campaign-war-fps">${options(rates.map(rate => [String(rate), t('{rate} frames a second', {rate})]), String(rates[rates.length > 2 ? 1 : rates.length - 1]))}</select></label>
        </div>
        <div class="btn-row">
          <button type="button" id="campaign-war-export" class="btn btn-primary btn-sm">${escapeHtml(t('Export the war'))}</button>
          <button type="button" id="campaign-war-stop" class="btn btn-ghost btn-sm" hidden>${escapeHtml(t('Stop'))}</button>
        </div>
        <progress id="campaign-war-progress" max="1" value="0" hidden></progress>
        <p id="campaign-war-export-status" class="side-note" role="status" aria-live="polite"></p>
        <a id="campaign-war-download" class="btn btn-ghost btn-sm" href="#" hidden></a>`;
    }

    /* A field being typed in is not drawn again under the caret: the editor
       is redrawn when it loses the focus. */
    function typing() {
      const focused = doc.activeElement;
      return Boolean(focused?.closest?.('#campaign-war-editor') && focused.matches('input:not([type]), input[type="text"], input[type="number"]'));
    }

    function renderEditor({force = false} = {}) {
      if (!mounted || !isOpen() || playerMode()) return;
      if (!force && typing()) { pendingRender = true; renderScrubber(); syncSideColours(); return; }
      pendingRender = false;
      renderWarPicker();
      const host = node('campaign-war-editor');
      if (!draft) {
        host.innerHTML = `<p class="side-note">${escapeHtml(t('Start a war, give it its sides, then place its units on the map on the days they stand there.'))}</p>`;
        renderScrubber();
        drawStage();
        return;
      }
      const exportBusy = Boolean(running);
      const exportPart = node('campaign-war-export-part');
      const savedExport = exportPart && exportBusy ? exportPart : null;
      const sourceRows = sources().map(row => [row.id, `${row.name}${row.realm_name ? ` (${row.realm_name})` : ''}`]);
      host.innerHTML = `
        <details class="campaign-war-part" open><summary>${escapeHtml(t('War'))}</summary>
          <div class="campaign-war-row">
            <label class="travel-field"><span>${escapeHtml(t('Title'))}</span><input data-war-field="title" maxlength="120" value="${escapeHtml(draft.title)}" placeholder="${escapeHtml(t('Untitled war'))}"></label>
            <label class="travel-field"><span>${escapeHtml(t('Subtitle'))}</span><input data-war-field="subtitle" maxlength="200" value="${escapeHtml(draft.subtitle)}"></label>
          </div>
          <label class="campaign-war-check"><input type="checkbox" data-war-field="title_card"${draft.title_card ? ' checked' : ''}><span>${escapeHtml(t('Open the export with a title card'))}</span></label>
        </details>
        <details class="campaign-war-part" open><summary>${escapeHtml(t('Sides'))}</summary>
          <ul class="campaign-war-list">${sidesMarkup()}</ul>
          <button type="button" class="btn btn-ghost btn-sm" data-add-side${draft.sides.length >= 8 ? ' disabled' : ''}>${escapeHtml(t('Add a side'))}</button>
        </details>
        <details class="campaign-war-part" open><summary>${escapeHtml(t('Units'))}</summary>
          <ol class="campaign-war-list">${unitsMarkup()}</ol>
          <div class="campaign-war-row">
            ${sourceRows.length ? `<select data-add-saved aria-label="${escapeHtml(t('Add a saved regiment or fleet'))}"><option value="">${escapeHtml(t('Add a saved regiment or fleet'))}</option>${options(sourceRows, '')}</select>`
              : `<p class="side-note">${escapeHtml(t('No saved regiments or fleets'))}</p>`}
            <button type="button" class="btn btn-ghost btn-sm" data-add-new="army">${escapeHtml(t('New army'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-add-new="fleet">${escapeHtml(t('New fleet'))}</button>
          </div>
        </details>
        <details class="campaign-war-part" open><summary>${escapeHtml(t('Shapes over time'))}</summary>
          <ol class="campaign-war-list">${shapesMarkup()}</ol>
          <div class="btn-row">${SHAPES.map(([kind, label]) => `<button type="button" class="btn btn-ghost btn-sm" data-add-shape="${kind}">${escapeHtml(t(label))}</button>`).join('')}</div>
        </details>
        <details class="campaign-war-part" open><summary>${escapeHtml(t('Battles'))}</summary>
          <ul class="campaign-war-list">${battlesMarkup()}</ul>
        </details>
        <ul class="campaign-war-warnings" aria-label="${escapeHtml(t('Warnings'))}">${warningsMarkup()}</ul>
        <details class="campaign-war-part" id="campaign-war-export-part" open><summary>${escapeHtml(t('Export'))}</summary>${exportMarkup()}</details>`;
      if (savedExport) node('campaign-war-export-part').replaceWith(savedExport);
      renderScrubber();
    }

    // ------------------------------------------------------------ the stage

    function stageSize() {
      const canvas = node('campaign-war-canvas');
      const width = Math.max(320, Math.min(1920, Math.round((canvas?.clientWidth || 960) * (win.devicePixelRatio || 1))));
      return {width, height: Math.round(width * 9 / 16)};
    }

    function pixelRatio() {
      const iw = image?.naturalWidth || 2000, ih = image?.naturalHeight || 1000;
      return (iw / 1000) / (ih / 500);
    }

    function crop(width, height) {
      return timeline().theatre(plan || {units: [], shapes: [], battles: []}, project, width / height,
        {whole: wholeMap, pixel: pixelRatio()});
    }

    function drawStage() {
      const canvas = node('campaign-war-canvas');
      if (!canvas || !isOpen() || !timeline()) return;
      const {width, height} = stageSize();
      if (canvas.width !== width) { canvas.width = width; canvas.height = height; }
      const ctx = canvas.getContext('2d');
      const shown = plan || {sides: [], units: [], shapes: [], battles: [], ticker: [], dates: [],
        start_day: day, end_day: day + 1};
      const view = crop(width, height);
      timeline().drawFrame(ctx, {plan: shown, day, image, project, crop: view, width, height, overlays: Boolean(plan),
        battleDays: timeline().clashDays(speed)});
      drawPickMarks(ctx, view, width, height);
      const date = node('campaign-war-date');
      if (date) date.textContent = plan ? timeline().dateAt(plan, day) : '';
    }

    function drawPickMarks(ctx, view, width, height) {
      if (!pick) return;
      const at = (lon, lat) => {
        const p = project(lon, lat);
        return p ? [(p.x - view.x) / view.w * width, (p.y - view.y) / view.h * height] : null;
      };
      // The settlements a click can snap to, then the shape being drawn.
      ctx.fillStyle = 'rgba(244, 239, 227, 0.7)';
      for (const place of plan?.places || []) {
        const p = at(place.lon, place.lat);
        if (!p || p[0] < 0 || p[1] < 0 || p[0] > width || p[1] > height) continue;
        ctx.beginPath();
        ctx.arc(p[0], p[1], 2.5 * height / 540, 0, Math.PI * 2);
        ctx.fill();
      }
      const drawn = pick.points.map(([lon, lat]) => at(lon, lat)).filter(Boolean);
      if (!drawn.length) return;
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 2 * height / 540;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      drawn.forEach(([x, y], index) => (index ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      if (pick.kind === 'territory' && drawn.length > 2) ctx.closePath();
      ctx.stroke();
      ctx.setLineDash([]);
      for (const [x, y] of drawn) { ctx.beginPath(); ctx.arc(x, y, 4, 0, Math.PI * 2); ctx.fillStyle = '#ffffff'; ctx.fill(); }
    }

    function renderScrubber() {
      const scrub = node('campaign-war-scrub');
      if (!scrub) return;
      const start = plan?.start_day ?? 0, end = plan?.end_day ?? 1;
      scrub.min = String(start);
      scrub.max = String(end);
      scrub.step = '0.1';
      scrub.value = String(day);
      scrub.disabled = !plan;
      node('campaign-war-play').disabled = !plan;
      node('campaign-war-whole').checked = wholeMap;
    }

    function setDay(value) {
      day = Math.max(plan?.start_day ?? 0, Math.min(plan?.end_day ?? value, value));
      const scrub = node('campaign-war-scrub');
      if (scrub) scrub.value = String(day);
      drawStage();
    }

    function stopPlaying() {
      if (!playing) return;
      win.cancelAnimationFrame?.(playing.frame);
      playing = null;
      const button = node('campaign-war-play');
      if (button) { button.textContent = t('Play'); button.setAttribute('aria-pressed', 'false'); }
    }

    function play() {
      if (playing) { stopPlaying(); return; }
      if (!plan) return;
      if (day >= plan.end_day) day = plan.start_day;
      const button = node('campaign-war-play');
      button.textContent = t('Pause');
      button.setAttribute('aria-pressed', 'true');
      let last = null;
      const step = now => {
        if (!playing) return;
        if (last != null) setDay(day + (now - last) / 1000 * speed);
        last = now;
        if (day >= plan.end_day) { stopPlaying(); return; }
        playing.frame = win.requestAnimationFrame(step);
      };
      playing = {frame: win.requestAnimationFrame(step)};
    }

    // ------------------------------------------------------------ picking on the stage

    function stagePoint(event) {
      const canvas = node('campaign-war-canvas');
      const rect = canvas.getBoundingClientRect();
      if (!rect.width) return null;
      const fx = (event.clientX - rect.left) / rect.width, fy = (event.clientY - rect.top) / rect.height;
      const {width, height} = stageSize();
      const view = crop(width, height);
      const [lon, lat] = unproject(view.x + fx * view.w, view.y + fy * view.h);
      // The settlement nearest the click, if it is near enough to mean it.
      let best = null, bestDistance = SNAP_PX;
      for (const place of plan?.places || []) {
        const p = project(place.lon, place.lat);
        if (!p) continue;
        const px = (p.x - view.x) / view.w * rect.width, py = (p.y - view.y) / view.h * rect.height;
        const distance = Math.hypot(px - fx * rect.width, py - fy * rect.height);
        if (distance < bestDistance) { best = place; bestDistance = distance; }
      }
      if (best) return {place_id: best.id, name: best.name, lat: best.lat, lon: best.lon};
      return {place_id: '', name: '', lat: Number(lat.toFixed(4)), lon: Number(lon.toFixed(4))};
    }

    const PICK_HINTS = {
      keyframe: 'Click the map where the unit stands on that day. A click near a town stands it there.',
      siege: 'Click the besieged settlement.',
      supply: 'Click where the supply line starts, then where it ends.',
      blockade: 'Click one shore of the strait or port, then the other.',
      frontline: 'Click along the front, then Finish.',
      territory: 'Click round the land that changes hands, then Finish.',
    };

    function startPick(kind, target = {}) {
      cancelPick();
      stopPlaying();
      pick = {kind, points: [], places: [], ...target};
      node('campaign-war-pick').hidden = false;
      node('campaign-war-pick-text').textContent = t(PICK_HINTS[kind]);
      node('campaign-war-pick-finish').hidden = !['frontline', 'territory'].includes(kind);
      node('campaign-war-stage').classList.add('is-picking');
      if (!plan) refreshPlan({now: true});
      drawStage();
    }

    function cancelPick(message) {
      if (!pick) return;
      pick = null;
      node('campaign-war-pick').hidden = true;
      node('campaign-war-stage').classList.remove('is-picking');
      if (message) status(message);
      drawStage();
    }

    const pickDay = () => Math.round(day);

    function finishPick() {
      if (!pick || !draft) return;
      const {kind} = pick;
      if (kind === 'frontline') {
        if (pick.points.length < 2) { status(t('A frontline needs at least two points.'), true); return; }
        const version = {day: pick.version != null ? draft.shapes[pick.shape].versions[pick.version].day : pickDay(), points: pick.points};
        if (pick.shape == null) draft.shapes.push({id: newId('frontline'), kind, side_id: draft.sides[0]?.id || '', label: '', versions: [version], until_day: null});
        else if (pick.version != null) draft.shapes[pick.shape].versions[pick.version] = version;
        else {
          const shape = draft.shapes[pick.shape];
          shape.versions = shape.versions.filter(row => row.day !== version.day).concat(version).sort((a, b) => a.day - b.day);
        }
      } else if (kind === 'territory') {
        if (pick.points.length < 3) { status(t('Territory needs at least three points.'), true); return; }
        draft.shapes.push({id: newId('territory'), kind, side_id: '', realm: draft.sides[0]?.realm || '', label: '',
          points: pick.points, from_day: pickDay(), until_day: null});
      }
      cancelPick(t('Drawn.'));
      renderEditor({force: true});
      scheduleSave();
    }

    function pickClick(event) {
      if (!pick || !draft) return;
      const point = stagePoint(event);
      if (!point) return;
      const {kind} = pick;
      if (kind === 'keyframe') {
        const unit = draft.units[pick.unit];
        if (pick.frame != null) {
          Object.assign(unit.keyframes[pick.frame], point);
        } else {
          const last = unit.keyframes[unit.keyframes.length - 1];
          unit.keyframes.push({day: last ? Math.max(pickDay(), last.day + 1) : pickDay(), ...point});
          unit.keyframes.sort((a, b) => a.day - b.day);
        }
        cancelPick(point.name ? t('{unit} stands at {place}.', {unit: unit.name, place: point.name}) : t('{unit} stands in open country.', {unit: unit.name}));
      } else if (kind === 'siege') {
        if (!point.place_id) { status(t('Click a settlement to besiege it.'), true); return; }
        const start = pickDay();
        draft.shapes.push({id: newId('siege'), kind, side_id: draft.sides[0]?.id || '', label: '', place: point,
          from_day: start, until_day: start + 30});
        cancelPick(t('Siege of {place} drawn.', {place: point.name}));
      } else if (kind === 'supply' || kind === 'blockade') {
        pick.points.push([point.lon, point.lat]);
        pick.places.push(point);
        if (pick.points.length < 2) { drawStage(); return; }
        const start = pickDay();
        if (kind === 'supply') {
          draft.shapes.push({id: newId('supply'), kind, side_id: draft.sides[0]?.id || '', label: '',
            from: pick.places[0], to: pick.places[1], mode: 'march', from_day: start, until_day: null});
        } else {
          draft.shapes.push({id: newId('blockade'), kind, side_id: draft.sides[0]?.id || '', label: '',
            points: pick.points, from_day: start, until_day: null});
        }
        cancelPick(t('Drawn.'));
      } else {
        pick.points.push([point.lon, point.lat]);
        drawStage();
        return;
      }
      renderEditor({force: true});
      scheduleSave();
    }

    // ------------------------------------------------------------ export

    function blobBase64(blob) {
      return new Promise((resolve, reject) => {
        const reader = new win.FileReader();
        reader.onload = () => resolve(String(reader.result).split(',', 2)[1] || '');
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
      });
    }

    async function json(url, init) {
      const response = await request(url, init);
      let body = {};
      try { body = await response.json(); } catch (_error) { body = {}; }
      return {ok: response.ok, status: response.status, body};
    }

    const post = (url, body) => json(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

    async function jobStatus(job) {
      const {ok, body} = await json(`/api/generate/status?world_id=${encodeURIComponent(job)}`);
      if (!ok) throw new Error(say(body.i18n?.error, body.error) || t('Export progress is unavailable. Retry from this view.'));
      return body;
    }

    function failed(body) {
      const step = body.current_step ? say(body.i18n?.current_step, body.current_step) : '';
      return new Error(say(body.i18n?.error, body.error) || step || t('Export stopped. Previous exports are kept.'));
    }

    function exportStatus(text) {
      const line = node('campaign-war-export-status');
      if (line) line.textContent = text;
    }

    function exportBusy(value) {
      node('campaign-war-export').disabled = value;
      node('campaign-war-stop').hidden = !value;
      node('campaign-war-progress').hidden = !value;
      for (const id of ['campaign-war-format', 'campaign-war-seconds', 'campaign-war-fps']) node(id).disabled = value;
    }

    async function startExport() {
      if (running || !draft) return null;
      flushSave();
      const ready = await refreshPlan({now: true});
      if (!ready) return null;
      const format = FORMATS.find(row => row.value === node('campaign-war-format').value) || FORMATS[0];
      const seconds = Math.max(3, Math.min(180, Math.round(Number(node('campaign-war-seconds').value) || 20)));
      const fps = Number(node('campaign-war-fps').value) || format.rates[0];
      const run = running = {stopped: false, job: null};
      const link = node('campaign-war-download');
      link.hidden = true;
      if (downloadUrl) win.URL?.revokeObjectURL?.(downloadUrl);
      downloadUrl = '';
      exportBusy(true);
      node('campaign-war-progress').value = 0;
      exportStatus(t('Preparing the export…'));
      stopPlaying();
      try {
        const launched = await post('/api/animations', {kind: 'war', world_id: state.activeWorldId, war_id: draft.id,
          format: format.value, fps, seconds, title: ready.title});
        if (!launched.ok) throw new Error(say(launched.body.i18n?.error, launched.body.error) || t('Animation export could not start.'));
        run.job = launched.body.world_id;
        for (;;) {
          const body = await jobStatus(run.job);
          if (body.status === 'running') break;
          if (['failed', 'cancelled', 'idle', 'completed'].includes(body.status)) throw failed(body);
          if (run.stopped) return null;
          exportStatus(t('Queued; starts when other work finishes.'));
          await new Promise(resolve => win.setTimeout(resolve, STATUS_POLL_MS));
        }
        const frames = seconds * fps;
        const canvas = doc.createElement('canvas');
        canvas.width = format.width;
        canvas.height = format.height;
        const ctx = canvas.getContext('2d');
        const view = timeline().theatre(ready, project, format.width / format.height, {whole: wholeMap, pixel: pixelRatio()});
        exportStatus(t('Drawing the map at the export’s size…'));
        const picture = await exportPicture(format.width, view);
        if (run.stopped) return null;
        const titleFrames = timeline().titleFrameCount(frames, fps, ready.title_card);
        const battleDays = timeline().clashDays((ready.end_day - ready.start_day) / Math.max(1, (frames - titleFrames) / fps));
        for (let index = 0; index < frames; index += 1) {
          if (run.stopped) break;
          const at = timeline().frameDay(ready, index, frames, titleFrames);
          timeline().drawFrame(ctx, {plan: ready, day: at, image: picture, project, crop: view, width: format.width,
            height: format.height, title: timeline().titleWeight(index, titleFrames, fps), battleDays});
          const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.9));
          if (!blob) throw new Error(t('The war map could not draw this frame.'));
          const sent = await post('/api/animations/frame', {id: run.job, index, image: await blobBase64(blob)});
          if (!sent.ok) {
            if (sent.status === 410) throw failed(await jobStatus(run.job));
            throw new Error(say(sent.body.i18n?.error, sent.body.error) || t('The frame could not be sent.'));
          }
          node('campaign-war-progress').value = (index + 1) / frames * 0.9;
          exportStatus(t('Drawing frame {number} of {total}', {number: index + 1, total: frames}));
        }
        if (run.stopped) return null;
        for (;;) {
          const body = await jobStatus(run.job);
          if (body.status === 'completed') return finished(body.outputs, format.value, ready);
          if (['failed', 'cancelled', 'idle'].includes(body.status)) throw failed(body);
          node('campaign-war-progress').value = 0.9 + 0.1 * (Number(body.progress) || 0);
          exportStatus(t('Checking the animation…'));
          await new Promise(resolve => win.setTimeout(resolve, STATUS_POLL_MS));
        }
      } catch (error) {
        if (running === run) exportStatus(run.stopped ? t('Stopped; nothing was saved.') : error.message);
        return null;
      } finally {
        if (running === run) {
          running = null;
          exportBusy(false);
        }
      }
    }

    function finished(outputs, format, ready) {
      const url = outputs?.animation || '';
      if (!/^\/api\/animations\/download\?id=animation_[a-f0-9]{32}&file=animation\.(gif|mp4|webm)$/.test(url)) {
        throw new Error(t('The export returned no verified animation download.'));
      }
      const link = node('campaign-war-download');
      const name = `${String(ready.title || 'war').replace(/[^\p{L}\p{N}._-]+/gu, '-')}.${format}`;
      // The server names the file (its Content-Disposition outranks this
      // link's download name), so the name goes with the address.
      link.href = `${url}&name=${encodeURIComponent(name)}`;
      link.download = name;
      link.textContent = t('Download {name}', {name});
      link.hidden = false;
      node('campaign-war-progress').value = 1;
      exportStatus(t('Ready · {frames} frames', {frames: outputs.frames}));
      return outputs;
    }

    async function stopExport() {
      const run = running;
      if (!run) return;
      run.stopped = true;
      exportStatus(t('Stopping…'));
      if (run.job) {
        try { await post('/api/generate/cancel', {world_id: run.job}); } catch (_error) { /* the job stops when the frames stop */ }
      }
    }

    // ------------------------------------------------------------ rendering

    function render() {
      if (!mounted) mount();
      if (!mounted) return;
      const current = active();
      const button = node('campaign-war-open');
      if (button) {
        button.disabled = !current;
        button.hidden = playerMode();
      }
      if ((!current || playerMode()) && isOpen()) setOpen(false, {focus: false});
      if (!isOpen() || !current) return;
      renderEditor();
      drawStage();
    }

    // ------------------------------------------------------------ wiring

    const pair = value => String(value).split(':').map(Number);
    const dayValue = input => {
      const value = Math.round(Number(input.value));
      return input.value === '' || !Number.isFinite(value) ? null : Math.max(0, value - 1);
    };

    function edited() {
      scheduleSave();
    }

    function onInput(event) {
      const target = event.target;
      if (!draft) return;
      if (target.matches('[data-war-field]')) {
        const field = target.dataset.warField;
        draft[field] = target.type === 'checkbox' ? target.checked : target.value.trim();
        edited();
        return;
      }
      if (target.matches('[data-side-field]')) {
        const side = draft.sides[Number(target.dataset.side)];
        side[target.dataset.sideField] = target.value;
        // A realm chosen gives the side its colour, as the map paints it.
        if (target.dataset.sideField === 'realm') {
          side.colour = '';
          if (!side.name) side.name = realms().find(row => row.key === target.value)?.name || '';
          renderEditor({force: true});
        }
        edited();
        return;
      }
      if (target.matches('[data-unit-field]')) {
        draft.units[Number(target.dataset.unit)][target.dataset.unitField] = target.value;
        edited();
        return;
      }
      if (target.matches('[data-unit-strength]')) {
        const unit = draft.units[Number(target.dataset.unitStrength)];
        const people = Math.max(0, Math.round(Number(target.value) || 0));
        if (unit.kind === 'fleet') {
          const ships = Math.max(1, Math.round(people / 130));
          unit.units = {...unit.units, crew: Math.max(0, people - Math.round(people * 0.3)), marines: Math.round(people * 0.3),
            warships: unit.units.warships || ships};
        } else {
          // The new number keeps the unit's mix of arms.
          const now = ARMY.reduce((sum, [key]) => sum + Number(unit.units[key] || 0), 0);
          const mix = now ? ARMY.map(([key]) => [key, Number(unit.units[key] || 0) / now]) : [['infantry', 1]];
          unit.units = Object.fromEntries(ARMY.map(([key]) => [key, 0]));
          let left = people;
          mix.forEach(([key, share], index) => {
            const part = index === mix.length - 1 ? left : Math.round(people * share);
            unit.units[key] = Math.max(0, part);
            left -= unit.units[key];
          });
        }
        edited();
        return;
      }
      if (target.matches('[data-frame-day]')) {
        const [u, f] = pair(target.dataset.frameDay);
        const value = dayValue(target);
        if (value == null) return;
        draft.units[u].keyframes[f].day = value;
        draft.units[u].keyframes.sort((a, b) => a.day - b.day);
        edited();
        return;
      }
      if (target.matches('[data-version-day]')) {
        const [s, v] = pair(target.dataset.versionDay);
        const value = dayValue(target);
        if (value == null) return;
        draft.shapes[s].versions[v].day = value;
        draft.shapes[s].versions.sort((a, b) => a.day - b.day);
        edited();
        return;
      }
      if (target.matches('[data-shape-day]')) {
        const [s, field] = String(target.dataset.shapeDay).split(':');
        draft.shapes[Number(s)][field] = dayValue(target);
        edited();
        return;
      }
      if (target.matches('[data-shape-field]')) {
        draft.shapes[Number(target.dataset.shape)][target.dataset.shapeField] = target.value;
        edited();
        return;
      }
      if (target.matches('[data-battle-toggle]')) {
        const id = target.dataset.battleToggle;
        draft.battles = draft.battles.filter(row => row.battle_id !== id);
        if (target.checked) draft.battles.push({battle_id: id, sides: {}});
        edited();
        return;
      }
      if (target.matches('[data-add-saved]')) {
        const row = sources().find(item => item.id === target.value);
        if (!row) return;
        const snapshot = row.source?.snapshot || {};
        const side = draft.sides.find(item => item.realm && `realm_${item.realm.slice(1)}` === snapshot.realm_id) || draft.sides[0];
        const unit = {id: newId('unit'), name: row.name, side_id: side?.id || '', kind: row.kind, source_id: row.id,
          units: clone(active()?.force_states?.[row.id]?.left || snapshot.units || {}), keyframes: []};
        if (row.position) {
          unit.keyframes.push({day: pickDay(), place_id: snapshot.station || '', name: snapshot.station_name || '',
            lat: row.position.lat, lon: row.position.lon});
        }
        draft.units.push(unit);
        status(t('{force} joins {side}.', {force: row.name, side: side?.name || t('the war')}));
        renderEditor({force: true});
        edited();
        return;
      }
      if (target.id === 'campaign-war-format') renderEditor({force: true});
    }

    function onClick(event) {
      const target = event.target.closest('button');
      if (!target || !draft) return;
      const data = target.dataset;
      if ('addSide' in data) {
        const used = new Set(draft.sides.map(row => row.id));
        let n = draft.sides.length + 1;
        while (used.has(`side_${n}`)) n += 1;
        draft.sides.push({id: `side_${n}`, name: '', realm: '', colour: ''});
      } else if (data.sideRemove != null) {
        const gone = draft.sides.splice(Number(data.sideRemove), 1)[0];
        draft.units.forEach(unit => { if (unit.side_id === gone.id) unit.side_id = draft.sides[0].id; });
      } else if (data.addNew) {
        const kind = data.addNew;
        draft.units.push({id: newId('unit'), name: kind === 'fleet' ? t('New fleet') : t('New army'),
          side_id: draft.sides[0]?.id || '', kind, source_id: '',
          units: kind === 'fleet' ? {warships: 10, transports: 4, crew: 1120, marines: 480} : {infantry: 3000, archers: 1000, cavalry: 800, siege: 0},
          keyframes: []});
        renderEditor({force: true});
        startPick('keyframe', {unit: draft.units.length - 1});
        return;
      } else if (data.unitRemove != null) {
        draft.units.splice(Number(data.unitRemove), 1);
      } else if (data.frameAdd != null) {
        startPick('keyframe', {unit: Number(data.frameAdd)});
        return;
      } else if (data.framePick != null) {
        const [u, f] = pair(data.framePick);
        startPick('keyframe', {unit: u, frame: f});
        return;
      } else if (data.frameRemove != null) {
        const [u, f] = pair(data.frameRemove);
        draft.units[u].keyframes.splice(f, 1);
      } else if (data.addShape) {
        startPick(data.addShape);
        return;
      } else if (data.shapeRemove != null) {
        draft.shapes.splice(Number(data.shapeRemove), 1);
      } else if (data.versionAdd != null) {
        startPick('frontline', {shape: Number(data.versionAdd)});
        return;
      } else if (data.versionRedraw != null) {
        const [s, v] = pair(data.versionRedraw);
        startPick('frontline', {shape: s, version: v});
        return;
      } else if (data.versionRemove != null) {
        const [s, v] = pair(data.versionRemove);
        draft.shapes[s].versions.splice(v, 1);
      } else if (target.id === 'campaign-war-export') {
        startExport();
        return;
      } else if (target.id === 'campaign-war-stop') {
        stopExport();
        return;
      } else return;
      renderEditor({force: true});
      edited();
    }

    function wire() {
      const panel = node('campaign-war');
      node('campaign-war-open').addEventListener('click', () => setOpen(!isOpen()));
      node('campaign-war-close').addEventListener('click', () => setOpen(false));
      for (const id of ['campaign-board-open', 'campaign-battle-open']) {
        node(id)?.addEventListener('click', () => { if (isOpen()) setOpen(false, {focus: false}); });
      }
      node('campaign-war-new').addEventListener('click', () => {
        flushSave();
        stopPlaying();
        cancelPick();
        draft = blankWar();
        const realmRows = realms();
        draft.sides.forEach((side, index) => {
          if (realmRows[index]) { side.realm = realmRows[index].key; side.name = realmRows[index].name; }
        });
        draft.title = t('Untitled war');
        draft.start_day = null;
        plan = null;
        planAsked = '';
        day = active()?.clock?.day || 0;
        delete draft.day;
        renderEditor({force: true});
        save().then(() => refreshPlan({now: true}));
        node('campaign-war-editor').querySelector('[data-war-field="title"]')?.focus();
      });
      node('campaign-war-delete').addEventListener('click', async () => {
        if (!draft) return;
        const ok = await requestConfirmation({eyebrow: t('War animator'), title: t('Delete “{war}”?', {war: draft.title || t('Untitled war')}),
          description: t('The war leaves this campaign. Its battles stay in the battle log.'), confirmLabel: t('Delete')});
        if (!ok) return;
        const id = draft.id;
        win.clearTimeout(saveTimer);
        saveTimer = null;
        draft = null;
        plan = null;
        if (id) {
          try {
            await campaign.command({campaign_id: active()?.id, action: 'delete_war', war_id: id}, {render: false});
          } catch (error) { status(error.message, true); }
        }
        const wars = active()?.wars || [];
        select(wars.length ? wars[wars.length - 1].id : '');
        renderEditor({force: true});
        drawStage();
        status(t('War deleted.'));
      });
      node('campaign-war-select').addEventListener('change', event => { select(event.target.value); renderEditor({force: true}); drawStage(); });
      const editor = node('campaign-war-editor');
      editor.addEventListener('change', onInput);
      editor.addEventListener('input', event => {
        if (event.target.matches('input[type="text"], input:not([type]), input[type="number"]')
          && !event.target.matches('[data-frame-day], [data-version-day], [data-shape-day], [data-unit-strength]')) onInput(event);
      });
      editor.addEventListener('click', onClick);
      editor.addEventListener('focusout', () => win.setTimeout(() => { if (pendingRender && !typing()) renderEditor(); }, 0));
      node('campaign-war-scrub').addEventListener('input', event => { stopPlaying(); setDay(Number(event.target.value)); });
      node('campaign-war-play').addEventListener('click', play);
      node('campaign-war-speed').addEventListener('change', event => { speed = Number(event.target.value) || 5; });
      node('campaign-war-whole').addEventListener('change', event => { wholeMap = event.target.checked; drawStage(); });
      node('campaign-war-canvas').addEventListener('click', pickClick);
      node('campaign-war-pick-finish').addEventListener('click', finishPick);
      node('campaign-war-pick-cancel').addEventListener('click', () => cancelPick(t('Drawing cancelled.')));
      panel.addEventListener('keydown', event => {
        if (event.defaultPrevented) return;
        if (event.key === 'Enter' && pick && ['frontline', 'territory'].includes(pick.kind)) { event.preventDefault(); finishPick(); return; }
        if (event.key !== 'Escape') return;
        event.preventDefault();
        if (pick) cancelPick(t('Drawing cancelled.'));
        else setOpen(false);
      });
      win.addEventListener?.('resize', () => { if (isOpen()) drawStage(); });
      node('campaign-war-speed').innerHTML = SPEEDS.map(value =>
        `<option value="${value}"${value === speed ? ' selected' : ''}>${escapeHtml(t('{count} days a second', {count: value}))}</option>`).join('');
    }

    // Every campaign render (a save, a load, player mode) may change what the war reads.
    doc.addEventListener('atlas:campaign-rendered', () => {
      if (isOpen() && forWorld !== `${state.activeWorldId}/${active()?.id}`) setOpen(false, {focus: false});
      render();
    });
    doc.defaultView?.addEventListener('atlas:interface-language-changed', () => {
      if (isOpen() && plan) { planAsked = ''; refreshPlan({now: true}); }
      render();
    });
    /* Where on the stage, in its CSS pixels, a place is drawn. */
    function stagePixel(lon, lat) {
      const canvas = node('campaign-war-canvas');
      const rect = canvas?.getBoundingClientRect();
      const {width, height} = stageSize();
      const view = crop(width, height), point = project(lon, lat);
      if (!rect?.width || !point) return null;
      return {x: (point.x - view.x) / view.w * rect.width, y: (point.y - view.y) / view.h * rect.height};
    }

    return Object.freeze({mount, render, open: () => setOpen(true), close: () => setOpen(false),
      plan: () => plan, draft: () => draft, setDay, stagePixel, refresh: () => refreshPlan({now: true})});
  }

  /* The density a war export's map is drawn at: the smallest of `scales`
     whose picture puts a pixel under every pixel of a `width`-wide frame
     that shows `plateShare` of the map's width, else the densest there is.
     `have` is the shown picture's width, drawn at density `current`. */
  function exportScale({have, current = 1, width, plateShare = 1, scales = []}) {
    const wanted = width / Math.max(0.01, plateShare);
    const needed = Math.ceil(wanted / Math.max(1, have / Math.max(1, current)));
    return scales.find(value => value >= needed) || scales[scales.length - 1] || current;
  }

  return {create, blankWar, exportScale, ARMY, FLEET, SHAPES, FORMATS};
}));
