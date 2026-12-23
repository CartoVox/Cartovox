/* Living History in the Chronicle: run centuries of history, scrub its years,
   and ask why a border is where it is.

   The server runs the history (world/living_history.py) as a job and keeps
   its event log; this module shows it. A run arrives once as parcel outlines
   and ownership keyframes (GET history/eras), so scrubbing the Chronicle's
   year scale redraws the political map without asking the server anything:
   the owners in a year are the keyframe before it plus the few changes
   since. Clicking a border asks the server's tracer (GET history/why), which
   walks back through the events that made it to the ground it runs along.

   Pure helpers (ownersAt, capitalsAt, townsAt, politicalMarkup) are exported
   so they run under node in the tests. */
(function attachAtlasChronicleHistory(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasChronicleHistory = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function chronicleHistoryModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // A history year as the world's calendar writes it (web/world-calendar.js).
  const calendarYear = year => globalThis.AtlasWorldCalendar?.year?.(year) ?? year;
  // A sentence of a history record, its years in the world's calendar.
  const told = (row, field) => globalThis.AtlasWorldCalendar?.told?.(row, field) ?? String(row?.[field] ?? '');

  const finite = value => typeof value === 'number' && Number.isFinite(value);
  /* The tracer tells this many changes of hands before folding the rest. */
  const WHY_STEPS = 5;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));

  /* The last index in a sorted list whose key is at most `value`. */
  function lastAtMost(list, value, key) {
    let lo = 0;
    let hi = list.length - 1;
    let found = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (key(list[mid]) <= value) { found = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return found;
  }

  /* Who held each parcel at the end of `year`: the keyframe before it, then
     the changes since (a keyframe at K holds every change before K). */
  function ownersAt(owners, year) {
    const frames = owners?.keyframes || [];
    const k = lastAtMost(frames, year, frame => frame.year);
    const base = k >= 0 ? frames[k] : null;
    const owner = (base ? base.owner : owners?.initial || []).slice();
    const floor = base ? base.year : -Infinity;
    const changes = owners?.changes || [];
    let start = 0;
    if (base) start = lastAtMost(changes, floor - 1, row => row[0]) + 1;
    for (let index = start; index < changes.length; index += 1) {
      const [when, parcel, realm] = changes[index];
      if (when > year) break;
      if (when >= floor) owner[parcel] = realm;
    }
    return owner;
  }

  /* Each realm's capital parcel in `year` (realm index -> parcel). */
  function capitalsAt(capitals, year) {
    const out = new Map();
    (capitals || []).forEach(([when, realm, parcel]) => { if (when <= year) out.set(realm, parcel); });
    return out;
  }

  /* The towns whose story the run changed, as they stood in `year`. */
  function townsAt(towns, year) {
    return (towns || []).map(town => {
      if (finite(town.founded) && town.founded > year) return null;
      let name = town.name;
      (town.names || []).forEach(([when, called]) => { if (when === null || when <= year) name = called; });
      const ended = finite(town.ended) && town.ended <= year;
      const grown = (town.history || []).some(([when, what]) => what === 'grown' && when <= year);
      return {id: town.id, name, lon: town.lon, lat: town.lat, ended, endedYear: town.ended, grown,
              founded: town.founded};
    }).filter(Boolean);
  }

  function covers(eras, year) {
    return Boolean(eras) && finite(year) && year >= eras.start_year && year <= eras.end_year;
  }

  /* Path strings for every parcel ring and shared edge, in one projection. */
  function geometryPaths(eras, annotations) {
    // A parcel over a butterfly's or the icosahedron's cut is filled on
    // each lobe up to its edge (map-annotations.js ringRuns).
    const ring = points => (annotations.ringRuns || annotations.segments)(points.concat([points[0]]), annotations.projectWorld)
      .map(run => `M${run.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join('L')}Z`).join('');
    const line = points => annotations.segments(points, annotations.projectWorld)
      .map(run => `M${run.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join('L')}`).join('');
    return {
      parcels: (eras.geometry?.parcels || []).map(rings => rings.map(ring).join('')),
      edges: (eras.geometry?.edges || []).map(([a, b, lines]) => ({a, b, d: lines.map(line).join('')})),
    };
  }

  /* Where a realm's name can be read: on its capital, or a line above or
     below it, clear of the names already written; null where it would lie
     over one of them (the realm's ground still says its name on hover). */
  const LABEL = {letter: 5.6, line: 12};
  function clearSpot(taken, x, y, name) {
    const half = name.length * LABEL.letter / 2;
    for (const shift of [0, -LABEL.line, LABEL.line]) {
      const at = y + shift;
      if (taken.some(box => Math.abs(box.x - x) < box.half + half && Math.abs(box.y - at) < LABEL.line)) continue;
      taken.push({x, y: at, half});
      return at;
    }
    return null;
  }

  /* The political map of one year, as SVG markup for the Chronicle overlay. */
  function politicalMarkup(eras, year, {annotations, paths, highlight = null, labels = 24} = {}) {
    if (!covers(eras, year) || !annotations) return '';
    const geometry = paths || geometryPaths(eras, annotations);
    const owner = ownersAt(eras.owners, year);
    const realms = eras.realms || [];
    const byRealm = new Map();
    owner.forEach((realm, parcel) => {
      if (realm < 0) return;
      if (!byRealm.has(realm)) byRealm.set(realm, []);
      byRealm.get(realm).push(parcel);
    });
    const fills = [...byRealm.entries()].map(([realm, parcels]) => {
      const row = realms[realm] || {};
      const colour = /^#[0-9a-f]{6}$/i.test(row.colour || '') ? row.colour : '#999999';
      return `<path fill="${colour}" stroke="${colour}" d="${parcels.map(p => geometry.parcels[p] || '').join('')}"><title>${escape(row.name)}</title></path>`;
    }).join('');
    let borders = '';
    let frontier = '';
    geometry.edges.forEach(edge => {
      const a = owner[edge.a];
      const b = owner[edge.b];
      if (a === b) return;
      if (a >= 0 && b >= 0) borders += edge.d;
      else frontier += edge.d;
    });
    const roads = (eras.roads || []).filter(road => finite(road.year) && road.year <= year && road.line?.length > 1)
      .map(road => `<path class="history-road" d="${road.line.length ? annotations.segments(road.line, annotations.projectWorld)
        .map(run => `M${run.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join('L')}`).join('') : ''}"><title>${escape(t('{name} · built {year}', {name: road.name, year: calendarYear(road.year)}))}</title></path>`).join('');
    const towns = townsAt(eras.towns, year).map(town => {
      const {x, y} = annotations.projectWorld(town.lon, town.lat);
      const title = town.ended ? t('{name} · ended {year}', {name: town.name, year: calendarYear(town.endedYear)})
        : `${finite(town.founded) ? t('{name} · founded {year}', {name: town.name, year: calendarYear(town.founded)}) : town.name}${town.grown ? ` · ${t('a regional centre')}` : ''}`;
      return `<g class="history-town${town.ended ? ' is-ended' : ''}${town.grown ? ' is-grown' : ''}" transform="translate(${x.toFixed(1)} ${y.toFixed(1)})"><circle r="${town.grown ? 3.4 : 2.6}"></circle><title>${escape(title)}</title></g>`;
    }).join('');
    // Realm names at their capitals, the largest first, so a crowded year
    // shows the realms that matter rather than whichever came last.
    const centres = eras.centres || [];
    const capitals = capitalsAt(eras.capitals, year);
    const taken = [];
    const named = [...byRealm.entries()]
      .map(([realm, parcels]) => ({realm, parcels, area: parcels.reduce((sum, p) => sum + (centres[p]?.[2] || 0), 0)}))
      .sort((left, right) => right.area - left.area).slice(0, labels)
      .map(({realm, parcels}) => {
        const seat = capitals.has(realm) && owner[capitals.get(realm)] === realm ? capitals.get(realm) : parcels[0];
        const centre = centres[seat];
        if (!centre) return '';
        const {x, y} = annotations.projectWorld(centre[0], centre[1]);
        const at = clearSpot(taken, x, y, String(realms[realm]?.name || ''));
        return at === null ? ''
          : `<text class="history-realm-label" x="${x.toFixed(1)}" y="${at.toFixed(1)}">${escape(realms[realm]?.name)}</text>`;
      }).join('');
    const edge = highlight?.length
      ? `<path class="history-why-edge" d="${highlight.map(points => annotations.segments(points, annotations.projectWorld)
        .map(run => `M${run.map(p => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join('L')}`).join('')).join('')}"></path>` : '';
    return `<g class="history-political" data-year="${year}"><g class="history-realms">${fills}</g>`
      + `<path class="history-frontier" d="${frontier}"></path><path class="history-borders" d="${borders}"></path>`
      + `${roads}${towns}<g class="history-labels">${named}</g>${edge}</g>`;
  }

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const annotations = context.annotations
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapAnnotations : null)
      || (typeof require === 'function' ? require('./map-annotations.js') : null);
    const escapeHtml = context.escapeHtml || escape;
    const requestConfirmation = context.requestConfirmation || (async () => true);
    const setTimer = context.setTimeout || ((...args) => globalThis.setTimeout(...args));
    const onRun = context.onRun || (() => {});
    const onLoad = context.onLoad || (() => {});
    const redraw = context.redraw || (() => {});
    const trackWork = (task, options) => Helpers.trackWork(task, options, document);
    const listeners = [];
    const data = {worldId: null, status: null, eras: null, paths: null, pathsKey: '', why: null, polling: 0,
                  running: false, loading: null};
    let runWorld = null;
    const running = () => data.running && runWorld === state.activeWorldId;

    function listen(target, type, handler) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler);
      listeners.push([target, type, handler]);
    }

    function el() {
      const get = id => document.getElementById?.(id);
      return {
        panel: get('chronicle-history'), span: get('chronicle-history-span'), tempo: get('chronicle-history-tempo'),
        start: get('chronicle-history-start'), run: get('chronicle-history-run'), another: get('chronicle-history-another'),
        cancel: get('chronicle-history-cancel'), progress: get('chronicle-history-progress'),
        status: get('chronicle-history-status'), summary: get('chronicle-history-summary'),
        health: get('chronicle-history-health'), pins: get('chronicle-history-pins'),
        pinKind: get('chronicle-pin-kind'), pinRealm: get('chronicle-pin-realm'), pinOther: get('chronicle-pin-other'),
        pinSettlement: get('chronicle-pin-settlement'), pinName: get('chronicle-pin-name'),
        pinYear: get('chronicle-pin-year'), pinFrom: get('chronicle-pin-from'), pinTo: get('chronicle-pin-to'),
        pinAdd: get('chronicle-pin-add'), pinForm: get('chronicle-pin-form'),
        why: get('chronicle-why'), whyBody: get('chronicle-why-body'), whyClose: get('chronicle-why-close'),
        hint: get('chronicle-history-hint'),
      };
    }

    const worldUrl = suffix => `/api/worlds/${encodeURIComponent(state.activeWorldId)}/${suffix}`;

    async function getJson(url, options) {
      const response = await request(url, options);
      const body = await response.json();
      if (!response.ok) {
        const error = new Error(body.error || t('The history could not be read'));
        error.status = response.status;
        throw error;
      }
      return body;
    }

    function setStatus(message, isError = false) {
      const target = el().status;
      if (!target) return;
      target.textContent = message ? t(message) : '';
      target.classList?.toggle('is-error', Boolean(isError));
    }

    async function load({force = false} = {}) {
      const worldId = state.activeWorldId;
      if (!worldId || typeof request !== 'function') {
        Object.assign(data, {worldId: null, status: null, eras: null, why: null});
        render();
        return;
      }
      if (data.worldId === worldId && data.status && !force) { render(); return; }
      if (data.worldId !== worldId) Object.assign(data, {eras: null, paths: null, pathsKey: '', why: null});
      data.worldId = worldId;
      try {
        const status = await getJson(worldUrl('history'));
        if (state.activeWorldId !== worldId) return;
        data.status = status;
        if (status.has_run) {
          const eras = await getJson(worldUrl('history/eras'));
          if (state.activeWorldId !== worldId) return;
          if (eras.key !== data.eras?.key) Object.assign(data, {paths: null, pathsKey: ''});
          data.eras = eras;
        } else data.eras = null;
      } catch (error) {
        data.status = null;
        data.eras = null;
        setStatus(error.message, true);
      }
      render();
      if (data.eras) onLoad(data);
      redraw();
    }

    /* The political overlay for a year, or '' when the run does not reach it. */
    function markup(year, plate) {
      if (!covers(data.eras, year) || !annotations) return '';
      const mapAnnotations = plate ? {...annotations, projectWorld: plate.project} : annotations;
      const key = `${data.eras.key}|${plate?.id || 'equirectangular'}`;
      if (data.pathsKey !== key) {
        data.paths = geometryPaths(data.eras, mapAnnotations);
        data.pathsKey = key;
      }
      const highlight = data.why?.found && data.why.year === year ? data.why.edge : null;
      return politicalMarkup(data.eras, year, {annotations: mapAnnotations, paths: data.paths, highlight});
    }

    const active = year => covers(data.eras, year);
    const range = () => (data.eras ? {min: data.eras.start_year, max: data.eras.end_year} : null);

    function pinText(pin) { return told(pin, 'text') || pin.kind; }

    function renderPins() {
      const target = el().pins;
      if (!target) return;
      const pins = data.status?.pins || [];
      const outcomes = new Map((data.status?.pin_outcomes || []).map(row => [row.id, row]));
      target.innerHTML = pins.length ? pins.map(pin => {
        const outcome = outcomes.get(pin.id);
        const said = !outcome ? t('not yet run')
          : outcome.status === 'held_by_pin' ? (outcome.forced === 1 ? t('held by your pin · changed 1 outcome')
            : t('held by your pin · changed {count} outcomes', {count: outcome.forced}))
          : outcome.status === 'broken' ? t('could not hold · {reason}', {reason: told(outcome, 'reason')})
          : outcome.status === 'outside' ? t('outside the years run') : t('held without help');
        return `<article class="chronicle-pin is-${escapeHtml(outcome?.status || 'new')}"><span><strong>${escapeHtml(pinText(pin))}</strong><small>${escapeHtml(said)}</small></span><button type="button" class="icon-btn" data-history-unpin="${escapeHtml(pin.id)}" aria-label="${escapeHtml(t('Remove the pin “{pin}”', {pin: pinText(pin)}))}">×</button></article>`;
      }).join('') : '<p class="side-note" data-keep-note data-i18n="No pins yet.">No pins yet.</p>';
    }

    function renderPinForm() {
      const e = el();
      const status = data.status;
      if (!status || !e.pinKind) return;
      if (!e.pinKind.options?.length || e.pinKind.dataset?.filled !== 'yes') {
        e.pinKind.innerHTML = (status.pin_kinds || []).map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.label)}</option>`).join('');
        if (e.pinKind.dataset) e.pinKind.dataset.filled = 'yes';
      }
      const realms = (status.realms || []).map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('');
      if (e.pinRealm && e.pinRealm.dataset?.world !== data.worldId) {
        e.pinRealm.innerHTML = realms;
        if (e.pinOther) {
          e.pinOther.innerHTML = realms;
          // Two realms are asked for; offer two different ones.
          if ((status.realms || []).length > 1) e.pinOther.selectedIndex = 1;
        }
        if (e.pinSettlement) e.pinSettlement.innerHTML = (status.settlements || []).map(row => `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('');
        if (e.pinRealm.dataset) e.pinRealm.dataset.world = data.worldId;
      }
      const kind = (status.pin_kinds || []).find(row => row.id === e.pinKind.value) || (status.pin_kinds || [])[0];
      const needs = new Set(kind?.needs || []);
      if (kind?.id === 'border_holds') { needs.add('from_year'); needs.add('to_year'); }
      (e.pinForm?.querySelectorAll?.('[data-pin-field]') || []).forEach(field => {
        field?.classList?.toggle('hidden', !needs.has(field.dataset.pinField));
      });
    }

    function renderHealth() {
      const target = el().health;
      if (!target) return;
      const health = data.status?.health;
      if (!health) { target.innerHTML = ''; return; }
      const label = t({pass: 'Within scenario ranges', warning: 'Worth a look', error: 'Outside scenario ranges'}[health.status] || health.status);
      target.innerHTML = `<details><summary><i class="history-health-dot is-${escapeHtml(health.status)}"></i>${escapeHtml(t('{label} · {pass} of {count} {count|one:check|other:checks} {pass|one:passes|other:pass}', {label, pass: health.summary.pass, count: health.checks.length}))}</summary>`
        + `<p>${escapeHtml(health.limits || t('These checks describe the saved scenario; they do not establish historical realism.'))}</p>`
        + health.checks.map(check => `<p class="history-check is-${escapeHtml(check.status)}"><strong>${escapeHtml(check.title)}</strong> ${escapeHtml(check.message)}<small>${escapeHtml(check.expectation)}</small></p>`).join('')
        + '</details>';
      const model = data.status?.model;
      if (model) {
        const transport = model.transport || {};
        const provenance = value => t({author: 'Authored', generated_suggestion: 'Suggested', legacy: 'Unverified legacy', scenario: 'Scenario'}[value] || 'Unverified');
        const groundField = value => t({suitability: 'settlement suitability', elevation: 'elevation', precip_annual: 'annual rainfall', drainage_km2: 'river drainage', resource_development_potential: 'resource potential', seasonal_rain: 'seasonal rainfall', lake: 'lake coverage'}[value] || value);
        const food = data.status?.food_balance;
        const foodAmount = value => finite(value) ? deviceNumber(value, {maximumFractionDigits: 0}) : t('Unknown');
        target.innerHTML += `<details class="history-starting-conditions"><summary data-i18n="Starting conditions">Starting conditions</summary><p>${escapeHtml(model.scope)}</p>`
          + (model.population ? `<details><summary data-i18n="Starting population">Starting population</summary><p>${escapeHtml(model.population.basis)}</p><p>${escapeHtml(t("{residents} reference residents, including {supported} supported by the connected region's harvest surplus.", {residents: foodAmount(model.population.reference_residents), supported: foodAmount(model.population.residents_with_import_support)}))}</p><p>${escapeHtml(model.population.limits)}</p></details>` : '')
          + (model.reach ? `<details><summary data-i18n="Political reach">Political reach</summary><p>${escapeHtml(model.reach.basis)}</p><p>${escapeHtml(model.reach.isolation)}</p><p>${escapeHtml(model.reach.limits)}</p></details>` : '')
          + (model.ground ? `<details><summary data-i18n="Ground and capacity">Ground and capacity</summary><p>${escapeHtml(model.ground.limits)}</p><p>${escapeHtml(model.ground.capacity_basis)}</p><p>${escapeHtml(model.ground.variability_basis)}</p>`
            + (model.ground.food_capacity ? `<p>${escapeHtml(model.ground.food_capacity.basis)}</p>` : '')
            + (model.ground.wild_food ? `<p>${escapeHtml(t('History adds food beyond the fields.'))} ${escapeHtml(model.ground.wild_food.basis)}</p>` : '')
            + (model.ground.authored_staples?.length ? `<h4>${escapeHtml(t('Authored staples'))}</h4><p>${escapeHtml(t('Potential habitat within reach of history parcels. This reading does not estimate harvests.'))}</p><ul>`
              + model.ground.authored_staples.map(row => `<li><strong>${escapeHtml(row.name)}</strong> · ${escapeHtml(row.goods.join(', '))} · ${escapeHtml(row.parcels === null ? t('Habitat data unavailable') : t('Parcels in reach ({count})', {count: foodAmount(row.parcels)}))}</li>`).join('')
              + '</ul>' : '')
            + (model.ground.suitability_basis ? `<p>${escapeHtml(model.ground.suitability_basis)}</p>` : '')
            + (model.ground.fallback_fields?.length ? `<p>${escapeHtml(t('Default assumptions used for missing information: {fields}.', {fields: model.ground.fallback_fields.map(groundField).join(', ')}))}</p>` : '') + '</details>' : '')
          + (model.food ? `<details><summary data-i18n="Food and granaries">Food and granaries</summary>${['production', 'storage', 'access', 'mortality', 'migration'].map(key => `<p>${escapeHtml(model.food[key])}</p>`).join('')}`
            + (food ? `<div class="history-food-ledger"><strong>${escapeHtml(t('Latest annual food balance · year {year}', {year: calendarYear(food.year)}))}</strong><p>${escapeHtml(t('Amounts in {units}.', {units: model.food.units}))}</p>`
              + `<p>${escapeHtml(t('Opening stock {opening} + harvest {harvest} = consumed {consumed} + stored {stored} + discarded {discarded}.', {opening: foodAmount(food.opening), harvest: foodAmount(food.production), consumed: foodAmount(food.consumed), stored: foodAmount(food.closing), discarded: foodAmount(food.discarded)}))}</p>`
              + (food.sources ? `<p>${escapeHtml(t('Of the harvest: fields {fields}, fisheries {fisheries}, herds {herds}, wild food {wild}.', {fields: foodAmount(food.sources.farms), fisheries: foodAmount(food.sources.fisheries), herds: foodAmount(food.sources.herds), wild: foodAmount(food.sources.foraging)}))}</p>` : '')
              + `<p>${escapeHtml(t('Unmet need: {unmet} across {hungry} of {regions} connected {regions|one:region|other:regions}. Displayed totals are rounded.', {unmet: foodAmount(food.unmet), hungry: foodAmount(food.hungry_regions), regions: foodAmount(food.regions)}))}</p></div>` : '') + '</details>' : '')
          + `<p>${escapeHtml(t('Of {total} recorded {total|one:path|other:paths}, {represented} {represented|one:connects|other:connect} history parcels.', {represented: transport.represented_routes ?? 0, total: transport.source_routes ?? 0}))} ${escapeHtml(transport.limits)}</p>`
          + `<details><summary data-i18n="Route coverage">Route coverage</summary>${(transport.routes || []).map(row => `<p><strong>${escapeHtml(row.name || row.id)}</strong> · ${escapeHtml(row.kind)} · ${escapeHtml(row.omitted_reason || t('Represented in the history network.'))}</p>`).join('')}</details>`
          + '<details><summary data-i18n="Political starting assumptions">Political starting assumptions</summary><p data-i18n="Suggested relationships are optional story ideas used as initial conditions here. Authored choices retain their provenance.">Suggested relationships are optional story ideas used as initial conditions here. Authored choices retain their provenance.</p>'
          + (model.politics || []).filter(row => ['allies', 'rivals', 'disputes'].some(key => row[key]?.length)).map(row => `<p class="history-check"><strong>${escapeHtml(row.name)}</strong>`
            + ['allies', 'rivals', 'disputes'].filter(key => row[key]?.length).map(key => `<small>${escapeHtml(provenance(row.political_sources?.[key]))} · ${escapeHtml(t({allies: 'Allies', rivals: 'Rivals', disputes: 'Disputes'}[key]))}: ${escapeHtml(row[key].join(', '))}</small>`).join('') + '</p>').join('')
          + '</details></details>';
      }
    }

    /* Why the last run is out of date, or nothing. */
    function outOfDate() {
      const status = data.status;
      const reasons = (status?.has_run ? status.stale || [] : []).map(why => t({world: 'the world changed since this run', model: 'the history model changed since this run', pins: 'your pins changed since this run'}[why] || 'the saved inputs changed')).join(` ${t('and')} `);
      return reasons ? t('Out of date: {reasons}. Run it again to update.', {reasons}) : '';
    }

    /* Read says it too: a place renamed since the run keeps its old name in
       the run's events until the history is run again. */
    function renderStaleNote() {
      const text = outOfDate();
      document.getElementById?.('chronicle-stale-note')?.classList?.toggle('hidden', !text);
      const said = document.getElementById?.('chronicle-stale-text');
      if (said) said.textContent = text;
    }

    function renderSummary() {
      const target = el().summary;
      const status = data.status;
      if (!target) return;
      if (!status?.has_run) {
        target.textContent = t('Nothing has been run.');
        return;
      }
      const params = status.params || {};
      const tempo = (status.tempos || []).find(row => row.id === params.tempo)?.label || params.tempo;
      target.textContent = t('{span} {span|one:year|other:years} from year {start} · {tempo} · {events} {events|one:event|other:events} · {realms} {realms|one:realm|other:realms} standing at the end.', {
        span: params.span, start: calendarYear(params.start_year), tempo, events: status.event_count, realms: status.realms_alive })
        + (outOfDate() ? ` ${outOfDate()}` : '');
      target.classList?.toggle('is-stale', Boolean(outOfDate()));
    }

    function render() {
      const e = el();
      renderStaleNote();
      if (!e.panel) return;
      const hasWorld = Boolean(state.activeWorldId);
      if (e.run) e.run.disabled = !hasWorld || data.running;
      if (e.another) e.another.disabled = !hasWorld || data.running || !data.status?.has_run;
      if (e.cancel) e.cancel?.classList?.toggle('hidden', !data.running);
      if (e.progress) e.progress?.classList?.toggle('is-running', data.running);
      if (data.status?.params && document.activeElement !== e.span && e.span && !data.running && e.span.dataset?.world !== data.worldId) {
        e.span.value = String(data.status.params.span);
        if (e.tempo) e.tempo.value = data.status.params.tempo;
        if (e.start) e.start.value = String(data.status.params.start_year);
        if (e.span.dataset) e.span.dataset.world = data.worldId;
      }
      preview();
      renderSummary();
      renderHealth();
      renderPins();
      renderPinForm();
      renderWhy();
      if (e.hint) e.hint?.classList?.toggle('hidden', !data.eras);
    }

    function params(variant) {
      const e = el();
      const read = (input, fallback) => {
        const number = Math.round(Number(String(input?.value ?? '').trim() || fallback));
        return Number.isFinite(number) ? number : fallback;
      };
      return {span: Math.max(100, Math.min(600, read(e.span, 400))), tempo: e.tempo?.value || 'steady',
              start_year: read(e.start, 0), variant};
    }

    async function run(variant = Number(data.status?.params?.variant || 0)) {
      if (!state.activeWorldId || data.running) return;
      const worldId = state.activeWorldId;
      const ticket = ++data.polling;
      const body = params(variant);
      data.running = true;
      runWorld = worldId;
      render();
      setProgress(0, t('Starting the run…'));
      try {
        await getJson(worldUrl('history/run'), {method: 'POST', headers: {'Content-Type': 'application/json'},
                                                 body: JSON.stringify(body)});
        if (ticket === data.polling) poll(worldId, ticket);
      } catch (error) {
        if (ticket === data.polling && state.activeWorldId === worldId) {
          setStatus(error.message, true);
        }
        finishRun(worldId, ticket);
      }
    }

    function finishRun(worldId, ticket) {
      if (ticket !== data.polling) return;
      data.running = false;
      runWorld = null;
      render();
      if (state.activeWorldId === worldId) redraw();
    }

    function setProgress(percent, text) {
      const e = el();
      if (e.progress) {
        e.progress.style?.setProperty?.('--history-progress', `${Math.max(0, Math.min(100, percent))}%`);
        e.progress.setAttribute?.('aria-valuenow', String(Math.round(percent)));
      }
      setStatus(text);
    }

    function poll(worldId, ticket) {
      setTimer(async () => {
        const current = () => ticket === data.polling && state.activeWorldId === worldId;
        let continued = false;
        try {
          if (!current()) return;
          const job = await getJson(`/api/generate/status?world_id=${encodeURIComponent(worldId)}&since=0`);
          if (!current()) return;
          if (job.kind && job.kind !== 'living_history') throw new Error(t('Another job is running on this world'));
          if (job.status === 'running' || job.status === 'queued') {
            setProgress(Number(job.progress) || 0, (job.current_step && (globalThis.AtlasInterfaceLanguage?.say?.(job.i18n?.current_step, job.current_step) ?? job.current_step)) || t('Running…'));
            poll(worldId, ticket);
            continued = true;
            return;
          }
          if (job.status === 'completed') {
            setProgress(100, '');
            // Keep the run's relief through both the history and Chronicle
            // readbacks, even if the map catalogue arrives between them.
            await load({force: true});
            if (current()) await onRun(data);
          } else {
            setStatus(job.status === 'cancelled'
              ? 'Stopped. Run again to carry on.'
              : (job.error || 'The run failed.'), job.status !== 'cancelled');
          }
        } catch (error) {
          if (current()) setStatus(error.message, true);
        } finally {
          if (!continued) finishRun(worldId, ticket);
        }
      }, 450);
    }

    async function cancel() {
      if (!data.running || !state.activeWorldId) return;
      try {
        await getJson('/api/generate/cancel', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                               body: JSON.stringify({world_id: state.activeWorldId})});
        setStatus('Stopping at the end of this year…');
      } catch (error) { setStatus(error.message, true); }
    }

    async function savePins(pins, control) {
      try {
        const status = await trackWork(() => getJson(worldUrl('history/pins'), {
          method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pins}),
        }), {control, working: t('Saving…'), notice: false});
        data.status = {...status, pin_outcomes: data.status?.pin_outcomes || [], has_run: data.status?.has_run,
                       params: data.status?.params, health: data.status?.health,
                       event_count: data.status?.event_count, realms_alive: data.status?.realms_alive,
                       stale: [...new Set([...(data.status?.stale || []).filter(why => why !== 'pins'),
                                           ...(data.status?.has_run ? ['pins'] : [])])]};
        render();
        setStatus(data.status.has_run ? 'Pin saved. It holds from the next run.' : 'Pin saved.');
      } catch (error) { setStatus(error.message, true); }
    }

    function addPin() {
      const e = el();
      const kind = e.pinKind?.value;
      if (!kind) return;
      const value = input => {
        const text = String(input?.value ?? '').trim();
        return text === '' ? null : text;
      };
      const pin = {kind};
      const visible = field => !field?.closest?.('[data-pin-field]')?.classList?.contains('hidden');
      if (visible(e.pinRealm)) pin.realm = value(e.pinRealm);
      if (visible(e.pinOther)) pin.other = value(e.pinOther);
      if (visible(e.pinSettlement)) pin.settlement = value(e.pinSettlement);
      if (visible(e.pinName)) pin.name = value(e.pinName);
      if (visible(e.pinYear)) pin.year = value(e.pinYear);
      if (visible(e.pinFrom)) pin.from_year = value(e.pinFrom);
      if (visible(e.pinTo)) pin.to_year = value(e.pinTo);
      const pins = (data.status?.pins || []).map(row => ({...row}));
      pins.push(pin);
      return savePins(pins, e.pinAdd);
    }

    function removePin(id, control) {
      const pins = (data.status?.pins || []).filter(row => row.id !== id);
      return savePins(pins, control);
    }

    /* Why is this border here? */
    async function trace(lon, lat, year) {
      if (!active(year) || !state.activeWorldId) return null;
      const worldId = state.activeWorldId;
      try {
        const why = await getJson(`${worldUrl('history/why')}?lon=${lon.toFixed(3)}&lat=${lat.toFixed(3)}&year=${year}`);
        if (state.activeWorldId !== worldId) return null;
        data.why = why;
      } catch (error) {
        data.why = {found: false, message: error.message};
      }
      renderWhy();
      redraw();
      return data.why;
    }

    function renderWhy() {
      const e = el();
      if (!e.why || !e.whyBody) return;
      const why = data.why;
      e.why?.classList?.toggle('hidden', !why);
      if (!why) { e.whyBody.innerHTML = ''; return; }
      if (!why.found) { e.whyBody.innerHTML = `<p class="side-note">${escapeHtml(told(why, 'message'))}</p>`; return; }
      // Newest first, back towards the ground: each change of hands with the
      // pressure that tripped it, the rest of its chain folded away.
      const shown = (why.steps || []).slice(0, WHY_STEPS);
      const steps = shown.map(step => {
        const [first, ...rest] = step.causes || [];
        const more = rest.map(cause => `<p><span>${escapeHtml(cause.label)}</span> ${escapeHtml(told(cause, 'value'))}</p>`).join('')
          + (step.consequence ? `<p><span data-i18n="Then">Then</span> ${escapeHtml(told(step, 'consequence'))}</p>` : '');
        return `<li><strong>${escapeHtml(t('Year {year} — {title}', {year: calendarYear(step.year), title: told(step, 'title')}))}</strong>`
          + `<small>${escapeHtml([...new Set(step.places || [])].join('; '))}</small>`
          + (first ? `<p><span>${escapeHtml(first.label)}</span> ${escapeHtml(told(first, 'value'))}</p>` : '')
          + (more ? `<details><summary data-i18n="The whole chain">The whole chain</summary>${more}</details>` : '') + '</li>';
      }).join('');
      const earlier = (why.steps || []).length - shown.length;
      e.whyBody.innerHTML = `<p class="history-why-lead">${escapeHtml(t('The border between {a} and {b} in year {year}.', {a: '\u0001', b: '\u0002', year: calendarYear(why.year)}))
        .replace('\u0001', `<strong>${escapeHtml(why.border.a.name)}</strong>`).replace('\u0002', `<strong>${escapeHtml(why.border.b.name)}</strong>`)}</p>`
        + (steps ? `<ol class="history-why-steps">${steps}</ol>` : '<p class="side-note" data-i18n="No event of the run moved it.">No event of the run moved it.</p>')
        + (earlier > 0 ? `<p class="side-note">${escapeHtml(earlier === 1 ? t('…and 1 earlier change of hands on these two provinces.')
          : t('…and {count} earlier changes of hands on these two provinces.', {count: earlier}))}</p>` : '')
        + `<p class="history-why-origin">${escapeHtml(told(why, 'origin'))}</p><p class="history-why-ground">${escapeHtml(why.geography?.text || '')}</p>`;
    }

    function clearWhy() { data.why = null; renderWhy(); redraw(); }

    function preview() {
      const {span, start_year: start} = params(0);
      const branch = document.getElementById('chronicle-branch')?.selectedOptions?.[0]?.textContent || t('Canon');
      const point = document.getElementById('chronicle-year')?.textContent || t('Undated');
      const text = t('Viewing {branch} · Return point {point}. Generate canon from {start} to {end} · Pins {pins}.', {
        branch, point, start: calendarYear(start), end: calendarYear(start + span - 1),
        pins: data.status?.pins?.length || 0,
      });
      const output = document.getElementById('chronicle-history-preview');
      if (output) output.textContent = text;
      return text;
    }

    async function reviewRun(another) {
      const world = state.activeWorldId;
      const variant = Number(data.status?.params?.variant || 0) + Number(another);
      const consequence = document.getElementById('chronicle-history-consequences')?.textContent;
      const ok = await requestConfirmation({
        eyebrow: t('Living history'),
        title: another ? t('Try another history?') : data.status?.has_run ? t('Run the history again?') : t('Review run'),
        description: [preview(), consequence].filter(Boolean).join(' '),
        confirmLabel: another ? t('Run another history') : t('Run history'),
      });
      if (ok && world === state.activeWorldId) run(variant);
    }

    function init() {
      const e = el();
      listen(e.span, 'input', preview);
      listen(e.start, 'input', preview);
      listen(document.getElementById('chronicle-context-run'), 'click', preview);
      listen(document.getElementById('chronicle-stale-open'), 'click', () => document.getElementById('chronicle-context-run')?.click());
      listen(e.run, 'click', () => reviewRun(false));
      listen(e.another, 'click', () => reviewRun(true));
      listen(e.cancel, 'click', cancel);
      listen(e.pinKind, 'change', renderPinForm);
      listen(e.pinAdd, 'click', addPin);
      listen(e.pins, 'click', event => {
        const button = event.target?.closest?.('[data-history-unpin]');
        if (button) removePin(button.dataset.historyUnpin, button);
      });
      listen(e.whyClose, 'click', clearWhy);
      render();
    }

    function dispose() {
      while (listeners.length) {
        const [target, type, handler] = listeners.pop();
        target.removeEventListener?.(type, handler);
      }
      data.polling += 1;
      data.running = false;
      runWorld = null;
    }

    return Object.freeze({init, dispose, load, render, markup, active, range, running, trace, clearWhy, run, cancel,
                          data: () => data});
  }

  return {create, ownersAt, capitalsAt, townsAt, covers, politicalMarkup, geometryPaths};
}));
