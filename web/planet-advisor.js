/* CartoVox Planet Advisor: could this world exist, and who would live in it.

   One panel on the World map that reads what the simulation already knows
   and answers the questions an author asks first:

     * a verdict, from the evidence-backed health report -- plates, water,
       climate, ecology and people checked against each other, each
       finding with a place on the map and, where one exists, a repair;
     * where people thrive: the settlement hearths the civilization model
       chose, and why each one;
     * the civilization chain -- soils, crops, farming, water, settlement,
       trade, polity -- as the maps this world already carries, one click
       each, so the chain can be read off the ground rather than asserted.

   Nothing here is computed anew: the advisor reads saved fields and the
   catalogue, and every claim links to the map it came from. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlanetAdvisor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  /* The chain, rung by rung, and the catalogue view that shows each rung.
     A rung with no available view is shown greyed with the reason, never
     dropped: the chain is the argument, the maps are the evidence. */
  const CHAIN = Object.freeze([
    { key: 'soils', title: 'Soils', views: ['soils', 'soil_properties'],
      why: 'Fertile ground is where the chain starts: deep, wet, not too rocky.' },
    { key: 'crops', title: 'Crops', views: ['domestication'],
      why: 'What could be domesticated here, and where farming first spread from.' },
    { key: 'farming', title: 'Farming', views: ['agricultural_calendar'],
      why: 'How long the growing window is, and how many harvests a year it allows.' },
    { key: 'water', title: 'Water', views: ['water_security', 'groundwater'],
      why: 'Rain, rivers and aquifers: the surplus that stays through a drought.' },
    { key: 'settlement', title: 'Settlement', views: ['civilization'],
      why: 'Where dense societies form: mild, watered, flat, near a coast or a great river.' },
    { key: 'trade', title: 'Trade', views: ['maritime_accessibility', 'border_trade', 'resources'],
      why: 'Harbours, port catchments and ore: what a place has that others want.' },
    { key: 'polity', title: 'Polity', views: ['realms'],
      why: 'The realms that grow from the surplus, and where their borders settle.' },
  ]);

  const SYSTEMS = Object.freeze([
    ['Tectonics', 'Plates', 'Do the mountains, rifts and island arcs follow from the plate motions?'],
    ['Terrain', 'Ground', 'Is the relief consistent with its own history?'],
    ['Hydrology', 'Water', 'Do rivers run where the ground sends them, and do lakes sit where they can?'],
    ['Climate', 'Climate', 'Do temperature, rainfall and wind agree with latitude, altitude and the sea?'],
    ['Ecology', 'Life', 'Do the biomes fit the climate under them?'],
    ['Civilization', 'People', 'Do settlements sit where people could actually live?'],
    ['Data integrity', 'Data', 'Are the saved fields whole and consistent?'],
  ]);
  // A system's label as its message: "Plates" alone is the atlas's plates.
  const SYSTEM_MESSAGES = Object.freeze({ Plates: 'Plates|tectonic' });
  /* On a disc there are no latitudes: its climate is laid in rings round
     the hub. */
  const DISC_QUESTIONS = Object.freeze({
    Climate: 'Do temperature, rainfall and wind agree with the distance from the hub, altitude and the sea?',
  });

  // Interface text and a health check's saved words in the reader's
  // language (web/interface-language.js, world/ui_text.py).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\|[a-z][a-z0-9-]*$/, '').replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;
  const checkText = (check, field) => say(check?.i18n?.[field], check?.[field]);

  // formatting.js loads after this module, so it is looked up when used.
  function escapeHtml(value) {
    return (typeof module !== 'undefined' && module.exports
      ? require('./formatting.js') : globalThis.AtlasFormatting).escapeHtml(value);
  }

  function verdictFor(report) {
    if (!report) return { title: t('What do the checks show?'), text: t('Reading the saved fields…'), tone: 'pending' };
    const unavailable = Helpers.notOnFlatWorld(report);
    if (unavailable) return { title: t('What do the checks show?'), text: unavailable, tone: 'pending' };
    const counts = report.counts || {};
    if (report.status === 'attention') {
      const count = counts.errors || 0;
      return { tone: 'attention', title: t('Checks need attention.'),
        text: count === 1
          ? t('1 integrity issue contradicts the rest of the world. Resolve it before exporting.')
          : t('{count} integrity issues contradict the rest of the world. Resolve them before exporting.', { count }) };
    }
    if (report.status === 'review') {
      const count = counts.warnings || 0;
      return { tone: 'review', title: t('Inspect flagged patterns.'),
        text: count === 1
          ? t('1 unusual pattern flagged by the saved checks deserves a closer look. Read the finding before accepting the world.')
          : t('{count} unusual patterns flagged by the saved checks deserve a closer look. Read the findings before accepting the world.', { count }) };
    }
    return { tone: 'healthy', title: t('No flagged issues.'),
      text: t('The saved report flags no issues in the checks it ran. Physical accuracy requires independent calibration.') };
  }

  function groupChecks(report, disc = null) {
    const checks = Array.isArray(report?.checks) ? report.checks : [];
    return SYSTEMS.map(([system, label, asked]) => {
      const question = (disc && DISC_QUESTIONS[system]) || asked;
      const rows = checks.filter(check => check.system === system);
      const findings = rows.filter(check => ['error', 'warning'].includes(check.status));
      const passed = rows.filter(check => check.status === 'pass');
      const limits = rows.filter(check => ['info', 'not_applicable'].includes(check.status));
      return { system, label, question, rows, findings, passed, limits };
    }).filter(group => group.rows.length);
  }

  function titleCase(text) {
    const value = String(text || '').trim();
    return value ? value.charAt(0).toUpperCase() + value.slice(1) : '';
  }

  function cradleLine(cradle) {
    const bits = [];
    if (cradle.biome) bits.push(t(cradle.biome));
    if (Number.isFinite(cradle.precip_mm)) bits.push(`${Math.round(cradle.precip_mm)} mm`);
    if (Number.isFinite(cradle.temp_annual_c)) bits.push(Units.format('temperature-c', cradle.temp_annual_c, { digits: 0 }));
    // The world's own coastal line (civilization.COASTAL_KM), not a number of its own.
    if (cradle.coastal) bits.push(t('coastal'));
    if (cradle.port) bits.push(t('harbour'));
    return bits.join(' · ');
  }

  function createApi(doc, win) {
    let initialized = false;
    let version = 0;
    const appState = Helpers.appState;
    const g = name => (typeof win[name] === 'function' ? win[name] : null);
    const el = id => doc.getElementById(id);
    const panel = () => el('planet-advisor-panel');
    const button = () => el('btn-planet-advisor');

    function catalogue() {
      const rows = Array.isArray(appState().mapCatalog) ? appState().mapCatalog : [];
      return rows.filter(row => row && row.id);
    }

    function viewFor(ids) {
      const rows = catalogue();
      for (const id of ids) {
        const row = rows.find(view => view.id === id);
        if (row && row.available !== false) return row;
      }
      return null;
    }

    function healthReport() {
      const world = appState().activeWorldData || {};
      return world.simulation_health || null;
    }

    function cradles() {
      const world = appState().activeWorldData || {};
      const rows = world.cradles || world.summary?.cradles || [];
      return Array.isArray(rows) ? rows.filter(row => Number.isFinite(row?.lat) && Number.isFinite(row?.lon)) : [];
    }

    function render(report) {
      const host = el('planet-advisor-body');
      const title = el('planet-advisor-verdict');
      if (!host) return;
      const verdict = verdictFor(report);
      if (title) title.textContent = verdict.title;
      const world = appState().activeWorldData || {};
      // A disc world's findings are placed on the disc: so far from its hub,
      // on a bearing (web/continent-maps.js discPlane), never a latitude.
      const record = world.region_world;
      const disc = record?.built && record.disc?.globe_radius_km ? record.disc : null;
      const plane = globalThis.AtlasContinentMaps?.discPlane;
      const known = (lat, lon) => Boolean(disc && plane && Number.isFinite(Number(lat)) && Number.isFinite(Number(lon)));
      // Past the rim is the hidden globe's sea, which the disc never shows.
      const beyond = (lat, lon) => known(lat, lon) && !plane.inside(disc, Number(lat), Number(lon));
      const onDisc = (lat, lon) => (!known(lat, lon) ? ''
        : `<small class="advisor-finding-place">${escapeHtml(beyond(lat, lon)
          ? t('Past the rim, on the hidden globe the disc is cut from: not on the disc')
          : plane.where(disc, Number(lat), Number(lon)))}</small>`);
      const groups = groupChecks(report, disc);
      const hearths = cradles().slice(0, 6);

      /* The same place, ground and repair the World overview's Simulation
         health shows (world/health_places.py, web/health-repairs.js): Show
         me frames and outlines the place, a repair is previewed before
         anything changes, and an imported world's finding says whose
         ground it is about. */
      const checkRow = check => {
        const location = check.location || null;
        const place = Array.isArray(check.place?.cells) && check.place.cells.length ? check.place : null;
        const centre = place?.center || location;
        const actions = [];
        if (centre && !beyond(centre.latitude, centre.longitude)) {
          actions.push(`<button type="button" class="advisor-action" data-tip="Centre the map on this place." data-advisor="focus" data-check-id="${escapeHtml(check.id)}" data-latitude="${Number(centre.latitude)}" data-longitude="${Number(centre.longitude)}" data-layer="${escapeHtml(location?.layer || 'relief')}" data-i18n="Show me">Show me</button>`);
        }
        const repair = check.repair || null;
        if (repair && (location || repair.kind === 'generation_setting')) {
          const label = repair.kind === 'guided_sculpt' ? 'Prepare repair' : 'Preview repair';
          actions.push(`<button type="button" class="advisor-action" data-tip="Inspect the suggested repair before changing the world." data-advisor="repair" data-check-id="${escapeHtml(check.id)}" data-i18n="${label}">${label}</button>`);
        }
        const detail = checkText(check, 'expectation') || checkText(check, 'suggested_action')
          || checkText(check, 'recommended_action') || '';
        const ground = check.ground
          ? `<small class="advisor-finding-ground">${escapeHtml(say(check.ground.i18n?.message, check.ground.message || ''))}</small>` : '';
        const whole = check.place?.kind === 'world'
          ? `<small class="advisor-finding-place">${escapeHtml(disc
            ? t('This is about the whole disc, so there is no one place to show.')
            : t('This is about the whole world, so there is no one place to show.'))}</small>` : '';
        const where = centre ? onDisc(centre.latitude, centre.longitude) : '';
        return `<li class="advisor-finding is-${escapeHtml(check.status)}">
          <span class="advisor-finding-icon" aria-hidden="true">${check.status === 'error' ? '!' : '△'}</span>
          <span class="advisor-finding-text"><strong>${escapeHtml(checkText(check, 'title') || check.id)}</strong>
            <small>${escapeHtml(checkText(check, 'message') || '')}</small>
            ${detail ? `<em>${escapeHtml(detail)}</em>` : ''}${ground}${whole}${where}</span>
          ${actions.length ? `<span class="advisor-finding-actions">${actions.join('')}</span>` : ''}
        </li>`;
      };

      const findings = groups.flatMap(group => group.findings);
      const consequences = [
        ['Integrity issues', findings.filter(row => row.status === 'error')],
        ['Patterns to review', findings.filter(row => row.status !== 'error')],
      ].filter(([,items]) => items.length).map(([title,items]) =>
        `<section class="advisor-section"><h4>${escapeHtml(t(title))}</h4>
          <ul class="advisor-findings">${items.map(checkRow).join('')}</ul></section>`).join('');
      const systems = groups.map(group => `<div class="advisor-system ${group.findings.length ? 'has-findings' : 'is-clear'}">
          <div class="advisor-system-head" data-tip="${escapeHtml(t(group.question))}">
            <strong>${escapeHtml(t(SYSTEM_MESSAGES[group.label] || group.label))}</strong>
            <span>${escapeHtml(group.findings.length ? t('{count} to review', { count: group.findings.length })
              : group.passed.length === 1 ? t('1 check agrees') : t('{count} checks agree', { count: group.passed.length }))}</span>
          </div>

          ${group.limits.length ? `<small class="advisor-limits" data-tip="${escapeHtml(group.limits.map(row => row.message || row.title).join(' '))}">${escapeHtml(group.limits.length === 1 ? t('1 model limit noted') : t('{count} model limits noted', { count: group.limits.length }))}</small>` : ''}
        </div>`).join('');

      const chain = CHAIN.map((rung, index) => {
        const view = viewFor(rung.views);
        return `<button type="button" class="advisor-rung ${view ? '' : 'is-missing'}" data-advisor="view" data-view="${escapeHtml(view?.id || '')}" ${view ? '' : 'disabled'}
            data-tip="${escapeHtml(view ? `${t(rung.why)} ${t('Opens {view}.', { view: view.title || view.id })}` : `${t(rung.why)} ${t('This world has no measured map for it.')}`)}">
            <i>${index + 1}</i><span>${escapeHtml(t(rung.title))}</span></button>`;
      }).join('<span class="advisor-rung-link" aria-hidden="true"></span>');

      const hearthRows = hearths.map((cradle, index) => `<li class="advisor-hearth">
          <i>${index + 1}</i>
          <span><strong>${escapeHtml(cradle.name || titleCase(cradle.kind) || t('Hearth {number}', { number: index + 1 }))}</strong><small>${escapeHtml(cradleLine(cradle))}</small>${onDisc(cradle.lat, cradle.lon)}</span>
          <button type="button" class="advisor-action" data-tip="Centre the map on this place." data-advisor="focus" data-latitude="${Number(cradle.lat)}" data-longitude="${Number(cradle.lon)}" data-layer="civilization" data-i18n="Show me">Show me</button>
        </li>`).join('');

      const score = report && Number.isFinite(Number(report.score)) ? Number(report.score) : null;
      host.innerHTML = `
        <div class="advisor-verdict is-${escapeHtml(verdict.tone)}">
          ${score != null ? `<div class="advisor-score" aria-label="${escapeHtml(t('Check score: {score} out of 100', { score }))}" data-tip="${escapeHtml(t('A summary of the available checks: 100 less 18 per integrity issue and 5 per pattern to review. Physical accuracy requires independent calibration.'))}"><strong>${score}</strong><small data-i18n="/100 · check score">/100 · check score</small></div>` : ''}
          <p>${escapeHtml(verdict.text)}</p>
        </div>
        ${Helpers.notOnFlatWorld(report) ? '' : `<section class="advisor-section">
          ${score != null ? `<details><summary>${escapeHtml(t('Check score: {score} out of 100',{score}))}</summary>
            <p>${escapeHtml(t('A summary of the available checks: 100 less 18 per integrity issue and 5 per pattern to review. Physical accuracy requires independent calibration.'))}</p></details>` : ''}
          ${consequences}
          <h4 data-i18n="What the ground says">What the ground says</h4>
          ${systems || '<p class="advisor-empty" data-i18n="No health report is saved for this world yet.">No health report is saved for this world yet.</p>'}
        </section>`}
        <section class="advisor-section">
          <h4 data-i18n="Where people thrive">Where people thrive</h4>
          ${hearthRows ? `<ol class="advisor-hearths">${hearthRows}</ol>` : '<p class="advisor-empty" data-i18n="No settlement hearths were modelled for this world.">No settlement hearths were modelled for this world.</p>'}
        </section>
        <section class="advisor-section">
          <h4 data-i18n="The civilization chain">The civilization chain</h4>
          <p class="advisor-chain-note" data-i18n="Soils → crops → farming → water → settlement → trade → polity.">Soils → crops → farming → water → settlement → trade → polity.</p>
          <div class="advisor-chain">${chain}</div>
        </section>
        <section class="advisor-section advisor-more">
          <button type="button" class="advisor-link" data-advisor="tectonics" data-tip="Which tectonic constraints this world met, in the Tectonics audit." data-i18n="Plate audit">Plate audit</button>
          <button type="button" class="advisor-link" data-advisor="climate" data-tip="Click a cell and have its climate explained cause by cause." data-i18n="Explain a climate">Explain a climate</button>
          <button type="button" class="advisor-link" data-advisor="erosion" data-tip="What erosion moved, in the Erosion Lab." data-i18n="Erosion">Erosion</button>
          ${world.id ? `<a class="advisor-link" href="/api/worlds/${encodeURIComponent(world.id)}/health" download="health report.json" data-tip="The full health report as JSON." data-i18n="Full report">Full report</a>` : ''}
        </section>`;
    }

    async function load() {
      const id = appState().activeWorldId;
      if (!id) { render(null); return; }
      const embedded = healthReport();
      if (embedded) { render(embedded); return; }
      render(null);
      const mine = ++version;
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/health`);
        const report = await response.json();
        if (mine !== version || appState().activeWorldId !== id) return;
        if (response.ok && appState().activeWorldData) appState().activeWorldData.simulation_health = report;
        render(response.ok ? report : null);
      } catch (_error) {
        if (mine === version) render(null);
      }
    }

    function open() {
      const host = panel();
      if (!host) return;
      host.classList.remove('hidden');
      button()?.setAttribute('aria-pressed', 'true');
      load();
    }

    function close() {
      panel()?.classList.add('hidden');
      button()?.setAttribute('aria-pressed', 'false');
    }

    function toggle() {
      const host = panel();
      if (!host) return;
      if (host.classList.contains('hidden')) open(); else close();
    }

    function onAction(event) {
      const control = event.target.closest?.('[data-advisor]');
      if (!control || !panel()?.contains(control)) return;
      const kind = control.getAttribute('data-advisor');
      if (kind === 'focus') {
        const lat = Number(control.dataset.latitude);
        const lon = Number(control.dataset.longitude);
        const maps = win.AtlasContinentMaps?.instance;
        if (maps?.isOpen()) {
          if (!maps.focusPlace(lat, lon)) win.AtlasEditorBridge?.notify?.('info', t('This place lies outside the open map.'));
        } else {
          g('focusHealthFinding')?.(lat, lon, control.dataset.layer || 'relief', control.dataset.checkId || '');
        }
      } else if (kind === 'repair') {
        g('prepareHealthRepair')?.(encodeURIComponent(control.dataset.checkId || ''));
      } else if (kind === 'view') {
        if (!control.dataset.view) return;
        const maps = win.AtlasContinentMaps?.instance;
        if (maps?.isOpen()) {
          if (!maps.openCatalogView(control.dataset.view)) {
            win.AtlasEditorBridge?.notify?.('info', t('Open the World map to see this layer.'));
          }
        } else g('selectMapView')?.(control.dataset.view);
      } else if (kind === 'tectonics') {
        el('btn-director-audit')?.click();
      } else if (kind === 'climate') {
        el('btn-climate-explain')?.click();
      } else if (kind === 'erosion') {
        el('btn-erosion-lab')?.click();
      }
    }

    function init() {
      if (initialized) return;
      const host = panel();
      const toggleButton = button();
      if (!host || !toggleButton) return;
      initialized = true;
      toggleButton.addEventListener('click', toggle);
      el('btn-close-planet-advisor')?.addEventListener('click', close);
      doc.addEventListener('click', onAction);
      /* The map swallows pointer events for panning; keep the panel's own. */
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        host.addEventListener(type, event => event.stopPropagation());
      });
    }

    return Object.freeze({ init, open, close, toggle, load, render });
  }

  const api = { create: createApi, verdictFor, groupChecks, CHAIN, SYSTEMS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
