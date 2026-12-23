/* CartoVox saved-cell inspection and causal climate explanation. */
(function attachAtlasCellInspector(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCellInspector = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function cellInspectorModule() {
    'use strict';
    // A figure from toFixed in the reader's decimal mark (web/formatting.js).
    const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
    const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
    // The inspector's words in the reader's language (web/interface-language.js).
    // A reading's label is said from the catalog when it is a message.
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // The server's names, details and sentences in the reader's language,
    // from the messages the cell and climate-why routes send beside their
    // English (world/ui_text.py sidecars); in English, the answer itself.
    const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
    // How much each piece of evidence weighs, said as a reader would.
    const ROLE_LABELS = Object.freeze({
      decisive: 'Main reason', supporting: 'Also matters', uncertain: 'Not worked out',
    });

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      // Keep this direct alias shape visible to endpoint-contract extraction.
      // Runtime bootstrap always injects it; tests that only format values do
      // not need to call the transport.
      const fetchRequest = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value));
      const displayUnit = context.displayUnit || (() => '—');
      const displayUnitRange = context.displayUnitRange || (() => '—');
      const displayMetricUnit = context.displayMetricUnit || (() => '—');
      const currentUnits = context.currentUnits || (() => 'metric');
      const schemaVersion = Number(context.cellResponseSchemaVersion || 1);
      const listeners = [];
      let initialized = false;
      let inspectVersion = 0;
      let explanationVersion = 0;
      let activeCoordinates = null;
      let activeWhyHere = null;
      let landedSection = null;
      const authorDrafts = new Map();

      /* A globe names a place by latitude and longitude. A disc has a hub
         and a rim; a flat sheet has a middle and edges. */
      function worldShape() {
        const sheet = globalThis.AtlasFlatSheet;
        if (sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0) return 'flat';
        const disc = state.activeWorldData?.region_world?.disc;
        if (disc && Number(disc.globe_radius_km) > 0) return 'disc';
        return 'globe';
      }

      function placeText(lat, lon) {
        const la = Number(lat);
        const lo = Number(lon);
        const shape = worldShape();
        if (shape === 'disc') {
          const disc = state.activeWorldData.region_world.disc;
          const plane = globalThis.AtlasContinentMaps?.discPlane;
          if (plane?.where) return plane.where(disc, la, lo);
          const arc = 90 - la;
          const rho = 2 * Number(disc.globe_radius_km) * Math.sin(arc * Math.PI / 360);
          const turn = lo * Math.PI / 180;
          const x = rho * Math.sin(turn);
          const y = -rho * Math.cos(turn);
          return t('{distance} km from the hub, bearing {bearing}°', {
            distance: Math.round(Math.hypot(x, y)),
            bearing: Math.round((Math.atan2(x, y) * 180 / Math.PI + 360) % 360) % 360,
          });
        }
        if (shape === 'flat') {
          return globalThis.AtlasMapGeometry?.sheetMiddleText?.({ lat: la, lon: lo })
            || `${decimalText(Math.abs(la).toFixed(2))}°${la >= 0 ? 'N' : 'S'}, `
            + `${decimalText(Math.abs(lo).toFixed(2))}°${lo >= 0 ? 'E' : 'W'}`;
        }
        return `${decimalText(Math.abs(la).toFixed(2))}°${la >= 0 ? 'N' : 'S'}, `
          + `${decimalText(Math.abs(lo).toFixed(2))}°${lo >= 0 ? 'E' : 'W'}`;
      }

      /* Breathing room between the panel head and the reading it just
         scrolled to, so the heading does not sit flush against the rule. */
      const SECTION_GAP_PX = 6;

      /* The inspector reads as a short place summary, then task disclosures
         (Why here?, Terrain, Climate, Water, Life, Story) holding the full
         readings. Which are open is the author's, kept between cells and
         sessions; Why here? starts open. A tester's cell ran to 4,400 px of
         sections before this. */
      const GROUPS_KEY = 'cartovox.cellInspectorGroups.v1';
      const GROUPS_OPEN_BY_DEFAULT = Object.freeze(['why']);
      function groupStore() {
        try { return context.storage || globalThis.localStorage || null; } catch (_error) { return null; }
      }
      function openGroups() {
        try {
          const saved = JSON.parse(groupStore()?.getItem?.(GROUPS_KEY) || 'null');
          if (Array.isArray(saved)) return new Set(saved.map(String));
        } catch (_error) {
          // A damaged or refused store opens the defaults.
        }
        return new Set(GROUPS_OPEN_BY_DEFAULT);
      }
      function rememberGroup(key, open) {
        const groups = openGroups();
        if (open) groups.add(key); else groups.delete(key);
        try { groupStore()?.setItem?.(GROUPS_KEY, JSON.stringify([...groups])); } catch (_error) {
          // Private browsing: the group stays as it is for this cell.
        }
      }
      function cellGroup(key, label, hint, inner, open) {
        if (!String(inner || '').trim()) return '';
        return `<details class="cell-group" data-cell-group="${key}"${open.has(key) ? ' open' : ''}>
            <summary><span class="cell-group-label">${escapeHtml(t(label))}</span><span class="cell-group-hint">${escapeHtml(t(hint))}</span></summary>
            <div class="cell-group-body">${inner}</div>
          </details>`;
      }

      /* Scroll a reading into view inside the inspector, and move nothing
         else. `scrollIntoView` walks every scrollable ancestor, and the panel
         shell is one of them: it is `overflow: hidden`, so the browser
         scrolled it happily, it drew no scrollbar to scroll back, and its
         sticky head then sat on top of the very heading the author had asked
         to see. Only the body scrolls here, and the shell is put back. */
      function revealSection(section) {
        if (!section) return;
        // A reading inside a closed group opens it to land there; that is
        // not the author's choice, so it is not remembered.
        const group = section.closest?.('details.cell-group');
        if (group && !group.open) group.open = true;
        const body = elements.cellInspectorBody
          || doc.getElementById?.('cell-inspector-body');
        const shell = doc.getElementById?.('cell-inspector');
        if (shell?.scrollTop) shell.scrollTop = 0;
        // Focus still moves, so a screen reader reads the section landed on;
        // what it must not do is scroll.
        section.focus?.({ preventScroll: true });
        markLanded(section);
        /* The jump is deliberate, not animated. Taking focus cancels a smooth
           scroll that is still running — in either order — so the panel
           stayed exactly where it started and the link looked broken. The
           fading tint says where the reading landed instead. */
        if (body?.getBoundingClientRect && section.getBoundingClientRect) {
          const offset = section.getBoundingClientRect().top
            - body.getBoundingClientRect().top - SECTION_GAP_PX;
          body.scrollTop = Math.max(0, (body.scrollTop || 0) + offset);
        }
      }

      /* A moment of "you are here" that fades, rather than a border that
         stays lit until something else takes focus. */
      function markLanded(section) {
        if (landedSection && landedSection !== section) {
          landedSection.classList?.remove('is-landed');
        }
        if (!section.classList) return;
        section.classList.remove('is-landed');
        // Restart the animation when the same link is used twice.
        void section.offsetWidth;
        section.classList.add('is-landed');
        landedSection = section;
      }

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        // The Explain button is rebuilt with every inspected cell. Delegation
        // keeps one owned listener instead of attaching an untracked callback
        // to each transient button node.
        listen(doc, 'click', handleDocumentClick);
        listen(doc, 'change', handleDocumentChange);
        listen(doc, 'cartovox:map-names-changed', () => { void refreshNames(); });
        return controller;
      }

      function dispose() {
        context.disposeRockEditor?.();
        if (!initialized) return;
        initialized = false;
        for (const entry of listeners.splice(0)) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        inspectVersion += 1;
        explanationVersion += 1;
        activeCoordinates = null;
        activeWhyHere = null;
      }

      function cellValue(value, suffix = '', digits = null) {
        if (value == null || value === '') {
          return '<span class="cell-empty" data-i18n="not recorded">not recorded</span>';
        }
        const shown = typeof value === 'number' && digits != null
          ? decimalText(unsignedZero(value.toFixed(digits))) : value;
        return `${escapeHtml(shown)}${escapeHtml(suffix)}`;
      }

      function cellMeasurement(kind, value, digits = null) {
        if (value == null || value === '') {
          return '<span class="cell-empty" data-i18n="not recorded">not recorded</span>';
        }
        return escapeHtml(displayUnit(
          kind, value, digits, { fixed: digits != null }));
      }

      // The soil's water through the year: how full it is each season, what
      // the plants could take of what the sunlight asked for, and the year's
      // shortfall and overflow (Thornthwaite and Mather's water balance).
      function soilWaterRows(soil) {
        const seasons = ['midwinter', 'spring', 'midsummer', 'autumn'].map(name => soil.seasons?.[name]);
        const mm = currentUnits() === 'imperial' ? 1 : 0;
        const full = seasons.every(season => season?.storage != null)
          ? seasons.map(season => `${Math.round(season.storage * 100)}%`).join(' / ') : null;
        return [
          ['Soil water by season', cellValue(full),
            t("Share of the {capacity} the soil holds at field capacity, each season's mean.", { capacity: displayUnit('precipitation-mm', soil.capacity_mm) })],
          ['Evaporation, actual / possible', cellMeasurementRange('precipitation-mm', [soil.aet_mm, soil.pet_mm], mm),
            'What the soil gave up to plants and air over the year, against what the warmth could have evaporated.'],
          ['Water deficit / surplus', cellMeasurementRange('precipitation-mm', [soil.deficit_mm, soil.surplus_mm], mm),
            'Deficit: demand the dry soil could not meet. Surplus: water the full soil could not hold, which runs off.'],
          ['Seasonal deficit', cellMeasurementRange('precipitation-mm', seasons.map(season => season?.deficit_mm), mm)],
        ];
      }

      // A closed hollow holds no painted lake: say where its water goes.
      function hollowNote(hollow) {
        const flow = cellMeasurement('flow-m3s', hollow.inflow_m3s, 2);
        const share = typeof hollow.wet_share !== 'number' ? null
          : hollow.wet_share < 0.01 ? t('under 1%') : t('about {percent}%', { percent: Math.round(hollow.wet_share * 100) });
        if (hollow.kind === 'authored_dry') {
          return t('Kept dry by the author: water reaching this hollow ({flow}) passes on over its rim.', { flow });
        }
        if (hollow.kind === 'spilling_floor') {
          return t("This hollow's water ({flow}) spills over its rim without deepening into a lake.", { flow });
        }
        if (hollow.kind === 'playa') {
          return share
            ? t('A closed desert hollow: it receives {flow} and evaporates all of it, leaving a salt flat; {share} of its floor is wet in the settled year.', { flow, share })
            : t('A closed desert hollow: it receives {flow} and evaporates all of it, leaving a salt flat.', { flow });
        }
        return share
          ? t('A closed hollow: its water ({flow}) spreads level with the flat floor over {share} of its floor and evaporates there, without the depth to draw as a lake.', { flow, share })
          : t('A closed hollow: its water ({flow}) spreads level with the flat floor and evaporates there, without the depth to draw as a lake.', { flow });
      }

      function cellMeasurementRange(kind, values, digits = null) {
        if (!Array.isArray(values)
            || values.some(value => value == null || value === '')) {
          return '<span class="cell-empty" data-i18n="not recorded">not recorded</span>';
        }
        return escapeHtml(displayUnitRange(kind, values, digits, {
          fixed: digits != null,
          separator: ' / ',
        }));
      }

      // Open, dry ground: how hot it gets by day and how cold by night, and
      // for a sand an author described, what ordinary desert ground here
      // would reach instead (world/desert_ground.py derives both).
      function groundRows(ground) {
        const about = value => value == null
          ? cellValue(null) : t('about {value}', { value: cellMeasurement('temperature-c', value, 0) });
        if (ground.mode === 'fixed') {
          // The star never moves: one steady ground, clear or overcast,
          // with no midday or pre-dawn (world/fixed_light_ground.py).
          const warmest = ground.warmest || {};
          const coldest = ground.coldest || {};
          const ordinaryFixed = ground.described && warmest.ordinary_clear_c != null
            ? ` <small>${t('ordinary desert ground here: {value}', { value: about(warmest.ordinary_clear_c) })}</small>` : '';
          return [
            ['Ground', cellValue(ground.label)],
            ['Ground under clear skies', `${about(warmest.clear_c)}${ordinaryFixed}`],
            ['Ground under cloud', about(warmest.overcast_c)],
            ...(coldest.clear_c !== warmest.clear_c ? [['Ground in the coldest air, clear / cloud', cellMeasurementRange('temperature-c', [coldest.clear_c, coldest.overcast_c], 0)]] : []),
            ['Daily swing', cellValue('none: there is no day or night here')],
            ['Underfoot', cellValue(ground.underfoot)],
          ];
        }
        const summer = ground.summer || {};
        const winter = ground.winter || {};
        const ordinary = ground.described && summer.ordinary_midday_c != null
          ? ` <small>${t('ordinary desert ground here: {value}', { value: about(summer.ordinary_midday_c) })}</small>` : '';
        return [
          ['Ground', cellValue(ground.label)],
          ['Ground at midday in summer', `${about(summer.midday_c)}${ordinary}`],
          ['Ground before dawn in summer', about(summer.predawn_c)],
          ['Ground at midday / before dawn in winter', cellMeasurementRange('temperature-c', [winter.midday_c, winter.predawn_c], 0)],
          ['Underfoot', cellValue(ground.underfoot)],
          ...(ground.forcing?.atmosphere ? [
            ['Ground pressure model', cellValue('Dry-air grey column estimate')],
            ['Reference pressure / gravity', cellValue(`${ground.forcing.atmosphere.surface_pressure_bar} bar / ${ground.forcing.atmosphere.gravity_ms2} m/s²`)],
            ['Estimated summer pressure here', Number.isFinite(summer.atmosphere?.local_pressure_bar)
              ? cellValue(`${decimalText(summer.atmosphere.local_pressure_bar.toFixed(3))} bar`) : cellValue(null)],
          ] : []),
        ];
      }

      // A world whose star never moves: which band of light this place lies
      // in, and on land the frost and dew its steady ground keeps.
      function fixedLightRows(light, groundShown) {
        const band = { day: 'Day side', twilight: 'Twilight band', night: 'Night side' }[light.band];
        const rows = [
          ['Light', cellValue(band ? `${band}: ${light.note}` : light.note)],
          ['Star above the horizon', cellValue(light.stellar_elevation_deg, '°', 1)],
          ['From the terminator', cellMeasurement('distance-km', light.terminator_distance_km, 0)],
        ];
        if (light.frost_words) {
          // Open, dry ground has its own rows below (groundRows).
          if (!groundShown) {
            rows.push(['Ground, clear sky', cellMeasurement('temperature-c', light.ground_c, 0)]);
            rows.push(['Ground with the weather', cellMeasurementRange('temperature-c', light.weather_range_c, 0)]);
          }
          rows.push(['Frost and dew', cellValue(light.frost_words)]);
          if (light.trapped_ice_fraction != null) {
            rows.push(['Trapped ice', cellValue(light.trapped_ice_fraction * 100, '%', 0)]);
          }
        }
        return rows;
      }

      /* Hazard and weather-climate readings, only the ones that apply here. */
      function hazardRows(hz) {
        return [
          ['Earthquakes', hz.seismic],
          ['Tsunami', hz.tsunami],
          ['Snow', hz.snow],
          ['Monsoon', hz.monsoon],
          ['Tropical cyclones', hz.cyclones],
          ['Frequent storms', hz.storms],
        ].filter(([, value]) => value).map(([label, value]) => [label, cellValue(value)]);
      }

      /* The place's year: its climate chart and its almanac
         (web/place-climate.js), drawn on request. */
      function placeClimateButtons() {
        if (!globalThis.AtlasPlaceClimate) return '';
        // The night sky over the place, in Sky & planet (sky-observatory.js).
        const sky = globalThis.AtlasSkyObservatory
          ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Inspect the night sky as seen from this cell." data-sky-here data-i18n="Night sky here">${escapeHtml(t('Night sky here'))}</button>` : '';
        return `<div class="cell-place-year">${[['chart', 'Climate chart', 'Compare monthly rainfall and temperature at this place.'],
          ['almanac', 'Almanac', 'Read the seasonal calendar for this place.']].map(([view, label, help]) =>
          `<button type="button" class="btn btn-ghost btn-sm" data-tip="${escapeHtml(t(help))}" data-place-climate="${view}" data-i18n="${label}">${escapeHtml(t(label))}</button>`).join('')}${sky}</div>`;
      }

      function cellRows(rows) {
        return rows.map(([label, value, help]) =>
          `<div class="cell-reading"><span${help ? ` title="${escapeHtml(t(help))}"` : ''}>${escapeHtml(t(label))}</span><strong>${t(String(value))}</strong></div>`
        ).join('');
      }

      async function handleDocumentClick(event) {
        const groupSummary = event.target?.closest?.('#cell-inspector details.cell-group > summary');
        if (groupSummary) {
          const details = groupSummary.parentElement;
          // The click toggles it after this listener: remember where it goes.
          if (details?.dataset?.cellGroup) rememberGroup(details.dataset.cellGroup, !details.open);
          return;
        }
        const retry = event.target?.closest?.('[data-cell-retry]');
        if (retry && activeCoordinates?.worldId === state.activeWorldId) {
          await inspect(activeCoordinates.latitude, activeCoordinates.longitude);
          return;
        }
        const canonLink = event.target?.closest?.('[data-why-open-canon]');
        if (canonLink && activeCoordinates?.worldId === state.activeWorldId) {
          const target = whyHereTarget(canonLink.dataset.whyOpenCanon);
          if (target) context.openCanon?.({ ...activeCoordinates, subject: target.subject });
          return;
        }
        const placeYear = event.target?.closest?.('#cell-inspector [data-place-climate]');
        if (placeYear && activeCoordinates?.worldId === state.activeWorldId) {
          const activeRingId = state.activeWorldData?.ring_system?.active_ring_id || '';
          globalThis.AtlasPlaceClimate?.open({
            document: doc, fetch: fetchRequest, worldId: activeCoordinates.worldId,
            lat: activeCoordinates.latitude, lon: activeCoordinates.longitude,
            name: activeCoordinates.name || '', ringId: activeRingId, units: currentUnits(),
            view: placeYear.dataset.placeClimate,
          });
          return;
        }
        const skyHere = event.target?.closest?.('#cell-inspector [data-sky-here]');
        if (skyHere && activeCoordinates?.worldId === state.activeWorldId) {
          const Event = doc.defaultView?.CustomEvent || globalThis.CustomEvent;
          if (Event) doc.dispatchEvent(new Event('cartovox:open-sky', { detail: {
            lat: activeCoordinates.latitude, lon: activeCoordinates.longitude, layer: 'stars' } }));
          return;
        }
        const adding = event.target?.closest?.('[data-cell-add-deposit]');
        if (adding) {
          context.addDepositAt?.(Number(adding.dataset.lat), Number(adding.dataset.lon));
          return;
        }
        const deposit = event.target?.closest?.('[data-cell-deposit]');
        if (deposit) {
          context.openDeposit?.(deposit.dataset.cellDeposit);
          return;
        }
        const waking = event.target?.closest?.('[data-cell-wake-volcano]');
        if (waking && activeCoordinates?.worldId === state.activeWorldId) {
          const site = wakeable.get(waking.dataset.cellWakeVolcano);
          if (site) context.wakeVolcano?.(site);
          return;
        }
        const gazetteer = event.target?.closest?.('[data-cell-gazetteer]');
        if (gazetteer && activeCoordinates?.worldId === state.activeWorldId) {
          context.openGazetteer?.(gazetteer.dataset.cellGazetteer);
          return;
        }
        const rename = event.target?.closest?.('[data-cell-name-entity]');
        if (rename && activeCoordinates
            && state.activeWorldId === activeCoordinates.worldId
            && typeof context.renameCanonicalName === 'function') {
          const selected = await context.renameCanonicalName(
            rename.dataset.cellNameEntity,
            rename.dataset.cellCurrentName || '');
          if (selected && state.activeWorldId === activeCoordinates.worldId) {
            await inspect(
              activeCoordinates.latitude, activeCoordinates.longitude);
          }
          return;
        }
        const sourceMap = event.target?.closest?.('[data-why-source-map]');
        if (sourceMap) {
          /* A map this world never rendered, or an id the evidence names
             that the catalogue does not, both used to do exactly nothing
             when clicked. Say which, rather than swallowing the click. */
          const shown = context.selectMapView?.(sourceMap.dataset.whySourceMap);
          if (shown === false) {
            context.announce?.(
              'unavailable', t('That map is not in this world'),
              t('{map} has not been rendered for this world, so it cannot be opened here.',
                { map: sourceMap.textContent.trim() || t('This map') }),
              t('Render the remaining maps from the map library, then follow this evidence again.'));
          }
          return;
        }
        const traceMoisture = event.target?.closest?.('[data-cell-trace-moisture]');
        if (traceMoisture) {
          // The map opens on the share the sentence was about.
          const viewId = traceMoisture.dataset.cellTraceMoisture;
          if (traceMoisture.dataset.cellTraceVariant) {
            context.setMapVariant?.(viewId, traceMoisture.dataset.cellTraceVariant);
          }
          if (context.selectMapView?.(viewId) === false) {
            context.announce?.(
              'unavailable', t('That map is not in this world'),
              t('{map} has not been rendered for this world, so it cannot be opened here.',
                { map: t('Moisture provenance') }),
              t('Render the remaining maps from the map library, then follow this evidence again.'));
          }
          return;
        }
        const inspectorLink = event.target?.closest?.(
          '[data-why-inspector-section]');
        if (inspectorLink) {
          revealSection(doc.getElementById?.(
            inspectorLink.dataset.whyInspectorSection));
          return;
        }
        const whyAction = event.target?.closest?.('[data-why-action]');
        if (whyAction) {
          await persistWhyHere(
            whyAction.dataset.whyAction, whyAction.dataset.whyTarget);
          return;
        }
        const button = event.target?.closest?.('#cell-why-run');
        if (!button || !activeCoordinates) return;
        if (state.activeWorldId !== activeCoordinates.worldId) return;
        explainClimate(
          activeCoordinates.latitude, activeCoordinates.longitude);
      }

      function handleDocumentChange(event) {
        const selector = event.target?.closest?.('#cell-why-target');
        if (!selector) return;
        renderWhyHereSelection(selector.value);
      }

      function whyHereTarget(targetId) {
        return (activeWhyHere?.targets || []).find(
          target => target.id === targetId) || null;
      }

      function whyHereDetail(target) {
        if (!target) return '<p class="cell-empty" data-i18n="No saved evidence is available for this subject.">No saved evidence is available for this subject.</p>';
        const evidence = (target.evidence || []).map(factor => `
          <article class="cell-causal-factor" data-evidence-role="${escapeHtml(factor.role)}">
            <div class="cell-causal-factor-head">
              <span class="cell-evidence-role">${escapeHtml(ROLE_LABELS[factor.role] ? t(ROLE_LABELS[factor.role]) : factor.role)}</span>
              <strong>${escapeHtml(factor.label)}</strong>
              <span>${escapeHtml(factor.value)}</span>
            </div>
            <p>${escapeHtml(factor.note || '')}</p>
            <div class="cell-causal-links">
              <button type="button" class="btn btn-ghost btn-sm"
                data-tip="Open the map layer this measurement comes from." data-why-source-map="${escapeHtml(factor.source_map)}">
                ${escapeHtml(t('{map} map', { map: factor.source_map_label }))}
              </button>
              <button type="button" class="btn btn-ghost btn-sm"
                data-tip="Inspect the underlying reading for this part of the explanation." data-why-inspector-section="${escapeHtml(factor.inspector_section)}">
                ${escapeHtml(t('{section} reading', { section: factor.inspector_label }))}
              </button>
            </div>
          </article>`).join('');
        return `
          <div class="cell-why-summary">
            <span class="cell-evidence-class">${escapeHtml(target.classification)}</span>
            <p>${escapeHtml(target.summary)}</p>
          </div>
          <div class="cell-causal-evidence">${evidence}</div>
          <p class="cell-grid-note"><strong data-i18n="What this cannot tell you:">What this cannot tell you:</strong> ${escapeHtml(target.limitation)}</p>
          <div class="cell-why-actions" aria-label="Why-here author actions" data-i18n-attrs="aria-label">
            <button type="button" class="btn btn-ghost btn-sm"
              data-tip="Keep the measured explanation as the accepted evidence for this cell." data-why-action="accept" data-why-target="${escapeHtml(target.id)}" data-i18n="Accept evidence">
              Accept evidence
            </button>
            <button type="button" class="btn btn-primary btn-sm"
              data-tip="Add your interpretation. CartoVox will keep the measured evidence beneath it." data-why-action="canon" data-why-target="${escapeHtml(target.id)}" data-i18n="Add to Compendium">
              Add to Compendium
            </button>
            <button type="button" class="btn btn-ghost btn-sm"
              data-tip="Write the author-facing explanation. The measured evidence remains attached and simulation data is unchanged." data-why-action="override" data-why-target="${escapeHtml(target.id)}" data-i18n="Override wording">
              Override wording
            </button>
          </div>`;
      }

      function renderWhyHereSelection(targetId) {
        const target = whyHereTarget(targetId);
        const content = doc.getElementById?.('cell-why-here-content');
        if (content) content.innerHTML = whyHereDetail(target);
        const link = doc.getElementById?.('cell-why-canon-link');
        if (link) link.innerHTML = state.loreOverrides?.notes?.[target?.canon_slug]
          ? canonLink(target) : '';
      }

      function renderWhyHere(data) {
        const whyHere = sayAll(data?.why_here);
        const targets = whyHere?.targets || [];
        activeWhyHere = targets.length ? whyHere : null;
        if (!targets.length) return '';
        const preferred = whyHereTarget(whyHere.preferred_target) || targets[0];
        const options = targets.map(target => `
          <option value="${escapeHtml(target.id)}"
            ${target.id === preferred.id ? 'selected' : ''}>
            ${escapeHtml(target.label)}
          </option>`).join('');
        return `
          <section id="cell-section-why-here" class="cell-why-here" tabindex="-1">
            <h4 data-i18n="Why here?">Why here?</h4>
            <label class="cell-why-target-label" for="cell-why-target" data-i18n="Explain">
              Explain
            </label>
            <select data-tip="Choose which reading from this cell to explain." id="cell-why-target" class="input">${options}</select>
            <div id="cell-why-here-content">${whyHereDetail(preferred)}</div>
            <p id="cell-why-here-status" class="cell-grid-note" role="status"></p>
            <div id="cell-why-canon-link">${state.loreOverrides?.notes?.[preferred.canon_slug]
              ? canonLink(preferred) : ''}</div>
          </section>`;
      }

      function canonLink(target) {
        return `<button type="button" class="btn btn-ghost btn-sm" data-why-open-canon="${escapeHtml(target.id)}" data-i18n="Read saved canon in Write">Read saved canon in Write</button>`;
      }

      async function persistWhyHere(action, targetId) {
        const target = whyHereTarget(targetId);
        if (!target || !['accept', 'canon', 'override'].includes(action)
            || !state.activeWorldId || !activeCoordinates) return;
        const worldId = state.activeWorldId;
        const version = inspectVersion;
        const draftKey = `${worldId}:${target.canon_slug}:${action}`;
        let authorText = '';
        if (action === 'canon') {
          authorText = await context.requestTextInput?.({
            title: t('Add canon for {subject}', { subject: target.subject }),
            description: t('Add your interpretation. CartoVox will keep the measured evidence beneath it.'),
            initial: authorDrafts.get(draftKey) || '', confirmLabel: t('Add to Compendium'), multiline: true,
          });
          if (authorText == null) return;
        } else if (action === 'override') {
          authorText = await context.requestTextInput?.({
            title: t('Override presentation for {subject}', { subject: target.subject }),
            description: t('Write the author-facing explanation. The measured evidence remains attached and simulation data is unchanged.'),
            initial: authorDrafts.get(draftKey) ?? target.summary ?? '', confirmLabel: t('Save wording'),
            multiline: true,
          });
          if (authorText == null) return;
        }
        if (action !== 'accept') authorDrafts.set(draftKey, authorText);
        const status = doc.getElementById?.('cell-why-here-status');
        if (status) status.textContent = t('Saving to the Compendium…');
        try {
          const note = action === 'accept'
            ? '> Evidence status: accepted as a working explanation.\n\n'
              + target.provenance_markdown
            : action === 'override'
              ? `> Presentation override: ${authorText.trim()}\n\n`
                + '## Measured evidence retained\n\n'
                + target.provenance_markdown
              : `# Canon decision — ${target.subject}\n\n${authorText.trim()}\n\n`
                + target.provenance_markdown;
          // One note, so it is filed again on whatever another window saved.
          const saved = await Helpers.updateLoreOverrides({ fetch: fetchRequest, label: t('the canon note on {subject}', { subject: target.subject }) }, worldId, overrides => {
            overrides.notes = { ...(overrides.notes || {}), [target.canon_slug]: note };
            return overrides;
          });
          authorDrafts.delete(draftKey);
          if (state.activeWorldId !== worldId) return;
          context.onLoreChanged?.(saved);
          const message = action === 'accept'
            ? t('Evidence accepted in Compendium notes.')
            : action === 'override'
              ? t('Author wording saved with measured evidence attached.')
              : t('Evidence and author canon added to Compendium notes.');
          if (status) status.textContent = t('{message} Simulation fields were not changed.', { message });
          const link = version === inspectVersion
            ? doc.getElementById?.('cell-why-canon-link') : null;
          if (link) link.innerHTML = canonLink(target);
          context.announce?.('completed', t('Why-here evidence saved'), message);
        } catch (error) {
          if (state.activeWorldId !== worldId) return;
          if (status) {
            status.textContent = action === 'accept'
              ? t('Could not save: {error}. Try again.', { error: error.message })
              : t('Could not save: {error}. Your draft is kept; choose the action again to retry.', { error: error.message });
          }
          context.announce?.('failed', t('Why-here evidence was not saved'), error.message);
        }
      }

      let lastReading = null;
      /* A name saved from this card (Edit all fields) or anywhere else: the
         open card is read again where it stands, with its scroll and the
         button the author is on. */
      async function refreshNames() {
        const { cellInspector: panel, cellInspectorBody: body } = elements;
        if (!lastReading || !panel || panel.classList?.contains('hidden')
            || lastReading.worldId !== state.activeWorldId) return;
        const { lat, lon, options, town } = lastReading;
        const top = body?.scrollTop || 0;
        const buttons = () => [...body?.querySelectorAll?.('button, a, summary, select, input') || []];
        const at = buttons().indexOf(doc.activeElement);
        await inspect(lat, lon, { selectionLabel: options.selectionLabel, selectionDetail: options.selectionDetail,
          renamedFrom: town || '\u0000' });
        if (body) body.scrollTop = top;
        if (at >= 0 && doc.activeElement === doc.body) buttons()[at]?.focus?.({ preventScroll: true });
      }

      async function inspect(lat, lon, options = {}) {
        if (!state.activeWorldId || !elements.cellInspector) return;
        context.disposeRockEditor?.();
        const worldId = state.activeWorldId;
        const version = ++inspectVersion;
        explanationVersion += 1;
        activeCoordinates = {
          worldId,
          latitude: Number(lat),
          longitude: Number(lon),
        };
        activeWhyHere = null;
        // Remembered so "Report this place" reports the cell being looked at,
        // rather than asking the tester to type the coordinates back in.
        state.reportPlace = {
          latitude: lat,
          longitude: lon,
          layer: state.activeLayer || 'relief',
        };
        context.claimWorldPanel?.('cell-inspector');
        elements.cellInspector.classList?.remove('hidden');
        if (elements.cellInspectorTitle && !options.renamedFrom) {
          elements.cellInspectorTitle.textContent = worldShape() === 'globe'
            ? `${decimalText(Math.abs(lat).toFixed(2))}°${lat >= 0 ? 'N' : 'S'} · `
              + `${decimalText(Math.abs(lon).toFixed(2))}°${lon >= 0 ? 'E' : 'W'}`
            : placeText(lat, lon);
        }
        if (elements.cellInspectorBody && !options.renamedFrom) {
          elements.cellInspectorBody.innerHTML =
            '<p class="cell-loading" data-i18n="Reading saved simulation fields…">Reading saved simulation fields…</p>';
        }
        try {
          const query = new URLSearchParams({ lat, lon, ...context.speciesStudy?.() });
          const response = await fetchRequest(
            `/api/worlds/${encodeURIComponent(worldId)}/cell?${query}`);
          const data = await response.json();
          if (version !== inspectVersion || state.activeWorldId !== worldId) return;
          if (!response.ok) throw new Error(data.error || t('cell query failed'));
          if (!data || Number(data.schema_version || 0) < 1
              || Number(data.schema_version || 0) > schemaVersion
              || !data.coordinates || !data.surface) {
            throw new Error(
              t('CartoVox components are out of sync. Fully close CartoVox, reopen it, and try again.')
            );
          }
          if (options.openNaturalRegion && data.natural_region?.id) {
            elements.cellInspector.classList?.add('hidden');
            context.showLandRegionPage?.(data.natural_region.id);
            return;
          }
          const town = data.civilization?.settlement?.name || '';
          if (options.renamedFrom && town && options.selectionLabel) {
            options.selectionLabel = String(options.selectionLabel).split(options.renamedFrom).join(town);
          }
          lastReading = { worldId, lat, lon, options, town };
          renderCell(data, options);
          fillStation(lat, lon, version, worldId);
          fillDeposits(lat, lon, version, worldId);
          fillGeosites(lat, lon, version, worldId);
          if (options.selectionLabel) {
            if (elements.cellInspectorTitle) {
              elements.cellInspectorTitle.textContent =
                String(options.selectionLabel);
            }
            if (elements.cellInspectorBody) {
              const detail = String(options.selectionDetail || '').trim();
              elements.cellInspectorBody.innerHTML = `
                <aside class="cell-map-selection" aria-label="Selected map marker" data-i18n-attrs="aria-label">
                  <span data-i18n="Selected place">Selected place</span>
                  <strong>${escapeHtml(options.selectionLabel)}</strong>
                  ${detail ? `<p>${escapeHtml(detail)}</p>` : ''}
                </aside>${elements.cellInspectorBody.innerHTML}`;
            }
          }
          context.mountRockEditor?.(
            elements.cellInspectorBody?.querySelector?.('[data-cell-rock-editor]'),
            {lat: Number(lat), lon: Number(lon)}, data.surface_geology);
          if (options.focusSection) {
            const section = doc.getElementById?.(options.focusSection);
            revealSection(section);
            // The compact drawer's body becomes scrollable after its first
            // layout. Reapply this requested landing after that layout, unless
            // another inspection or keyboard action has taken ownership.
            doc.defaultView?.requestAnimationFrame?.(() => {
              if (version === inspectVersion && state.activeWorldId === worldId
                  && doc.activeElement === section) revealSection(section);
            });
          }
          void showChronicleDate(worldId);
          if (options.explainClimate) {
            await explainClimate(lat, lon);
            // The explanation grows the panel above whatever was revealed,
            // so a reading asked to land on it lands again once it is there.
            if (version === inspectVersion) {
              revealSection(doc.getElementById?.(options.focusSection || 'cell-why'));
            }
          }
        } catch (error) {
          if (version !== inspectVersion || state.activeWorldId !== worldId) return;
          if (elements.cellInspectorBody) {
            elements.cellInspectorBody.innerHTML =
              `<p class="cell-error">${escapeHtml(t('Could not inspect this cell: {error}', { error: error.message }))}</p>
               <button type="button" class="btn btn-ghost btn-sm" data-cell-retry data-i18n="Try again">Try again</button>`;
          }
        }
      }

      /* Named deposits within reach of this cell (world/deposits.py), filled
         in after the cell so a first placement never holds the inspector. */
      function stationLine(key, text) {
        return [key, text == null || text === '' ? t('Not saved for this place.') : text];
      }

      /* Wind, heat, rain, the tide's period and sunrise for the place just
         opened. The hour of high water at a shore is not modelled. */
      async function fillStation(lat, lon, version, worldId) {
        const holder = elements.cellInspectorBody?.querySelector?.('[data-cell-station]');
        if (!holder) return;
        let card = null;
        try {
          const query = new URLSearchParams({ lat, lon });
          const response = await fetchRequest(
            `/api/worlds/${encodeURIComponent(worldId)}/station?${query}`);
          card = await response.json();
          if (!response.ok || card?.schema_version !== 1) card = null;
        } catch (_) {
          card = null;
        }
        if (version !== inspectVersion || state.activeWorldId !== worldId) return;
        const live = elements.cellInspectorBody?.querySelector?.('[data-cell-station]');
        if (!live) return;
        if (!card) {
          live.innerHTML = `<p class="cell-grid-note" data-i18n="The station could not be read.">${escapeHtml(t('The station could not be read.'))}</p>`;
          return;
        }
        const wind = card.wind
          ? [card.wind.from, card.wind.speed_m_s != null ? `${card.wind.speed_m_s} m/s` : null]
            .filter(Boolean).join(' · ')
          : null;
        const humidity = card.humidity == null ? null : `${Math.round(card.humidity * 100)}%`;
        const cloud = card.cloud == null ? null
          : `${Math.round(card.cloud * 100)}%${card.cloud_basis === 'rain' ? ` · ${t('Rain-linked cloud')}` : ''}`;
        const rain = card.rain_mm_day == null ? null : `${card.rain_mm_day} mm/d`;
        const pressure = card.pressure_hpa == null ? null : `${card.pressure_hpa} hPa`;
        const tide = card.tide_range_m == null ? null : `${card.tide_range_m} m`;
        const nextHigh = card.next_high_water == null ? null
          : [card.next_high_water, card.next_high_water_m == null ? null : `${card.next_high_water_m} m`]
            .filter(Boolean).join(' · ');
        const highWater = card.high_water_every_hours == null
          ? null : `${card.high_water_every_hours} h`;
        const sunrise = card.sunrise == null ? null
          : (card.sunrise_day == null ? card.sunrise : `${card.sunrise} · ${t('day {day}', { day: card.sunrise_day })}`);
        live.innerHTML = `${cellRows([
          stationLine('Wind', wind),
          stationLine('Temperature', card.temperature_c == null ? null : `${card.temperature_c}°`),
          stationLine('Humidity', humidity),
          stationLine('Cloud', cloud),
          stationLine('Year-mean rain', rain),
          stationLine('Pressure', pressure),
          stationLine('Tide range', tide),
          ...(nextHigh
            ? [stationLine('Next high water', nextHigh)]
            : [stationLine('High water every', highWater)]),
          stationLine('Sunrise', sunrise),
        ])}${(card.limits || []).includes('tide-hour')
          ? `<p class="cell-grid-note" data-i18n="The hour of high water at this shore is not modelled.">${escapeHtml(t('The hour of high water at this shore is not modelled.'))}</p>`
          : ''}`;
      }

      async function fillDeposits(lat, lon, version, worldId) {
        if (typeof context.depositsNear !== 'function') return;
        let rows = null;
        try {
          rows = await context.depositsNear(lat, lon);
        } catch (_) {
          rows = null;
        }
        if (version !== inspectVersion || state.activeWorldId !== worldId) return;
        const box = elements.cellInspectorBody?.querySelector?.('[data-cell-deposits]');
        if (!box) return;
        if (!rows) {
          box.innerHTML = '<p class="cell-grid-note" data-i18n="Named deposits could not be read.">Named deposits could not be read.</p>';
          return;
        }
        // The author adds one of their own here (deposit-editor.js).
        const add = typeof context.addDepositAt === 'function'
          ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Place a mineral deposit at the inspected coordinates." data-cell-add-deposit data-lat="${Number(lat)}" data-lon="${Number(lon)}">${escapeHtml(t('Add a deposit here'))}</button>` : '';
        box.innerHTML = (rows.length
          ? `<h5 data-i18n="Deposits nearby">Deposits nearby</h5><ul class="cell-deposit-list">${rows.map(row => `<li>
              <button type="button" class="cell-deposit" data-cell-deposit="${escapeHtml(row.id)}">
                <strong>${escapeHtml(row.label)}</strong>
                <span>${escapeHtml(row.mineral_name)} · ${escapeHtml(t(row.grade))} · ${escapeHtml(row.worked ? t('worked') : row.status === 'known' ? t('known') : t('undiscovered'))} · ${escapeHtml(displayUnit('distance-km', row.distance_km, 0))}</span>
              </button></li>`).join('')}</ul>`
          : '<p class="cell-grid-note" data-i18n="No named deposit within reach of this cell.">No named deposit within reach of this cell.</p>') + add;
      }

      /* The volcano kinds the Cataclysm Lab can wake (world/eruption.py
         WAKE_KINDS), and the ones listed for this cell by id. */
      const WAKE_KINDS = ['stratovolcano', 'caldera', 'shield', 'fissure', 'cinder', 'maar',
        'crater_lake', 'seamount', 'guyot'];
      let wakeable = new Map();

      /* Volcanoes, caves and coastal landforms within reach (world/geosites.py),
         filled in after the cell like the deposits; each opens its dossier. */
      async function fillGeosites(lat, lon, version, worldId) {
        if (typeof context.geositesNear !== 'function') return;
        let rows = null;
        try {
          rows = await context.geositesNear(lat, lon);
        } catch (_) {
          rows = null;
        }
        if (version !== inspectVersion || state.activeWorldId !== worldId) return;
        const box = elements.cellInspectorBody?.querySelector?.('[data-cell-geosites]');
        if (!box) return;
        const named = (rows || []).filter(row => row.gazetteer_id);
        wakeable = new Map();
        box.innerHTML = named.length
          ? `<h5 data-i18n="Landforms nearby">Landforms nearby</h5><ul class="cell-deposit-list">${named.map((row) => {
            // A volcano can be woken in the Cataclysm Lab (cataclysm-lab.js).
            const wakes = typeof context.wakeVolcano === 'function' && row.family === 'volcano'
              && WAKE_KINDS.includes(row.kind) && Number(row.elevation_m) > -200;
            if (wakes) wakeable.set(String(row.id), row);
            return `<li>
              <button type="button" class="cell-deposit" data-tip="${escapeHtml(t('Read the Compendium page for {name}.', {name: row.name}))}" data-cell-gazetteer="${escapeHtml(row.gazetteer_id)}">
                <strong>${escapeHtml(row.name)}</strong>
                <span>${escapeHtml([row.kind_label, row.status, displayUnit('distance-km', row.distance_km, 0)].filter(Boolean).join(' · '))}</span>
              </button>${wakes ? `<button type="button" class="btn btn-ghost btn-sm cell-wake-volcano" data-cell-wake-volcano="${escapeHtml(row.id)}" data-tip="${escapeHtml(t('Erupt {name} in the Cataclysm Lab and watch where its ash and lava go.', {name: row.name}))}">${escapeHtml(t('Wake this volcano'))}</button>` : ''}</li>`;
          }).join('')}</ul>`
          : '';
      }

      async function showChronicleDate(worldId) {
        const link = elements.cellInspectorBody?.querySelector?.('[data-cell-chronicle]');
        if (!link) return;
        let history = state.historicalMapData;
        if (history?.worldId !== worldId) {
          try {
            const reply = await fetchRequest('/api/worlds/' + encodeURIComponent(worldId) + '/historical-map');
            if (!reply.ok) return;
            history = await reply.json();
          } catch { return; } // Keep the timeline link available.
        }
        if (!link.isConnected || state.activeWorldId !== worldId) return;
        const era = history.eras?.find(row => row.id === history.active_era_id) || history.eras?.[0];
        const year = state.chronicleYear ?? era?.start_year;
        const date = Number.isFinite(year) ? t('Year {year}', {year}) : era?.year_label;
        if (date) link.textContent = t('Chronicle') + ' · ' + date + ' ↗';
      }

      function renderCell(data, options = {}) {
        // Drawn in the reader's language; the caller keeps the answer as sent.
        data = sayAll(data);
        const s = data.surface || {};
        const nr = data.natural_region || {};
        const c = data.climate || {};
        const h = data.hydrology || {};
        const sg = data.surface_geology || {};
        const gh = data.glacial_history || {};
        const gr = data.geological_resources || {};
        const e = data.ecology || {};
        const hazards = hazardRows(data.hazards || {});
        const civ = data.civilization || {};
        if (activeCoordinates) activeCoordinates.name = civ.settlement?.name || '';
        if (activeCoordinates) {
          state.mapSelection = {lat:activeCoordinates.latitude, lon:activeCoordinates.longitude,
            mark:state.mapSelection?.mark || null, realm:civ.realm};
        }
        const d = data.domestication || null;
        const f = data.fantasy || {};
        const isWater = s.kind === 'water';
        const isLake = s.water_body === 'lake';
        const elevationLabel = isWater
          ? (isLake ? 'Lake-bed elevation' : 'Seafloor elevation')
          : (s.elevation_m < 0 ? 'Ground below sea level' : 'Elevation');
        const hasTidalEstimate = ['ocean', 'coastal'].includes(h.tidal_scope);
        const tidalLabel = h.tidal_scope === 'ocean' ? 'Ocean tidal estimate'
          : h.tidal_scope === 'coastal' ? 'Regional coastal tide' : 'Tides';
        const tidalValue = hasTidalEstimate
          ? cellMeasurement('length-m', h.tidal_range_m, 2)
          : h.tidal_scope === 'lake_unresolved' ? t('Not modelled for lakes')
          : h.tidal_scope === 'inland' ? t('Not applicable inland') : cellValue(null);
        // Everything the world knows about the names at this cell lives in
        // the gazetteer; one button per name, only when a host can open it.
        const gazetteerLinks = typeof context.openGazetteer === 'function' ? [
          [civ.settlement?.name_entity_id, civ.settlement?.name],
          [civ.realm_entity_id, civ.realm],
          [nr.id ? `lands:${nr.id}` : null, nr.name],
          [e.biome_id != null && !isWater ? `biomes:${e.biome_id}` : null, e.biome],
        ].filter(([id, name]) => id && name).map(([id, name]) =>
          `<button type="button" class="cell-name-button" data-tip="${escapeHtml(t('Read the Compendium page for {name}.', {name: name}))}" data-cell-gazetteer="${escapeHtml(id)}">${escapeHtml(name)}</button>`) : [];
        const renameControl = (name, entityId) => {
          if (!name || !entityId) return cellValue(name);
          return `<button type="button" class="cell-name-button"
                    data-cell-name-entity="${escapeHtml(entityId)}"
                    data-cell-current-name="${escapeHtml(name)}"
                    title="Rename this canonical feature everywhere" data-i18n-attrs="title">
                    <span>${escapeHtml(name)}</span><small data-i18n="Rename">Rename</small>
                  </button>`;
        };
        const naturalRegionName = nr.name || nr.label;
        const naturalRegionValue = nr.id && naturalRegionName
          ? `<a href="#" class="cell-region-link" data-tip="Open the record for the land region containing this cell." data-ui-action="open-land-region" data-land-region="${escapeHtml(nr.id)}">${escapeHtml(nr.name || nr.label)}</a>`
          : cellValue(naturalRegionName);
        if (elements.cellInspectorTitle) {
          // A built island is the author's own ground, titled by its name,
          // not by the natural region round it as plain land.
          // The place's own name: "Open ocean · ocean" said the water twice
          // and "· land" said nothing the name did not.
          elements.cellInspectorTitle.textContent = s.built_island && !isWater
            ? `${s.built_island.name || t('Built island')} · ${t('Built ground')}`
            : (isWater ? e.biome : nr.name || e.biome) || t('Unclassified');
        }
        if (!elements.cellInspectorBody) return;
        // A settlement at this cell gets the same place-action row as its
        // lore card and its dossier (place-actions.js); this is already the
        // inspector, so Inspect is left out.
        const placeRow = civ.settlement?.id && globalThis.AtlasPlaceActions
          ? globalThis.AtlasPlaceActions.rowHtml({
            id: civ.settlement.id, name: civ.settlement.name,
            lat: data.coordinates?.cell_center_latitude,
            lon: data.coordinates?.cell_center_longitude,
          }, { omit: ['inspect'], worldId: state.activeWorldId })
          : '';
        // The place in brief, read before any group is opened: its name, height,
        // climate class, biome, water and the nearest settlement.
        const groups = openGroups();
        const unitText = (kind, value, digits) => (value == null || value === ''
          ? null : displayUnit(kind, value, digits, { fixed: digits != null }));
        const climateExplanation = `<section id="cell-why" class="cell-why" tabindex="-1">
            <h4 data-i18n="Why is the climate here?">Why is the climate here?</h4>
            <button type="button" data-tip="Trace the selected reading back to the measurements that explain it." id="cell-why-run" class="btn btn-ghost btn-sm" data-i18n="Explain this cell">Explain this cell</button>
          </section>`;
        const annualTemperature = unitText('temperature-c', c.temperature_annual_c, 1);
        const climateBrief = [
          isWater ? c.sea_ice?.name : (c.koppen?.code ? `${c.koppen.code} · ${c.koppen.name}` : null),
          annualTemperature && `${t('Annual temperature')} ${annualTemperature}`,
          unitText('precipitation-mm', c.precipitation_annual_mm, currentUnits() === 'imperial' ? 1 : 0),
        ].filter(Boolean).join(' · ');
        const waterBrief = h.river
          ? [h.named_river?.name || t('River'), h.river_regime && h.river_regime !== 'none' ? t(h.river_regime) : null,
            unitText('flow-m3s', h.mean_discharge_m3s, 0)].filter(Boolean).join(' · ')
          : h.lake ? t('Lake') : h.salt_pan ? t('Salt pan')
            : s.water_body === 'ocean' ? t('Open sea')
              : h.irrigation ? (h.irrigation.farmed ? t('Irrigated from water nearby') : t('Could be irrigated from water nearby'))
                : t('No river or lake');
        const nearest = civ.nearest_settlement;
        const nearestBrief = nearest
          ? [nearest.name, t(nearest.tier || 'Settlement'),
            Number(nearest.distance_km) > 0 ? unitText('distance-km', nearest.distance_km, 0) : t('here')]
            .filter(Boolean).join(' · ')
          : t('No settlement yet');
        // A wall the author drew, on this cell or beside it (world/walls.py),
        // named as a place is, and opened in the gazetteer like one.
        const wall = (data.editable_features || []).find(row => row.type === 'wall');
        const wallValue = wall && wall.applied_edit_id && typeof context.openGazetteer === 'function'
          ? `<button type="button" class="cell-name-button" data-cell-wall
                     data-tip="${escapeHtml(t('Read the Compendium page for {name}.', {name: wall.name}))}" data-cell-gazetteer="walls:${escapeHtml(wall.applied_edit_id)}">${escapeHtml(wall.name)}</button>`
          : cellValue(wall?.name);
        const summaryHtml = `<section id="cell-section-summary" class="cell-summary" tabindex="-1">
            <h4 data-i18n="This place">This place</h4>${cellRows([
              ['Place', cellValue(civ.settlement?.name || s.built_island?.name || nr.name || nr.label || e.biome)],
              ...(data.observed_feature_names?.length ? [['Observed Earth', cellValue(data.observed_feature_names.join(' · '))]] : []),
              ...(wall ? [['Wall', wallValue]] : []),
              [s.ice_thickness_m > 0 ? 'Ground under the ice' : elevationLabel, cellMeasurement('length-m', s.elevation_m, 0)],
              ...(data.torus ? [
                ['On the doughnut', cellValue(t(({ outer: 'The outer equator’s band', inner: 'The inner equator’s band',
                  north: 'The tube’s top', south: 'The tube’s underside' })[data.torus.side] || data.torus.side))
                  + ' · ' + escapeHtml(t('{degrees}° round the tube', { degrees: Math.round(data.torus.v_deg) }))],
                ['Gravity here', cellValue(data.torus.gravity_ms2, ' m/s²', 3),
                  'The doughnut’s own pull with its spin’s outward fling: lightest on the outer equator, strongest just hubward of the poles.'],
                ['Sunlight', cellValue(data.torus.sunlight_wm2, ' W/m²', 0)],
                ['In the ring’s shadow', escapeHtml(t('{hours} h a day, on average', { hours: unsignedZero(Number(data.torus.shadow_hours).toFixed(2)) })),
                  'Hours each day the sun is up but hidden behind the far side of the ring.'],
              ] : s.ring_gravity_ms2 != null ? [['Gravity here', cellValue(s.ring_gravity_ms2, ' m/s²', 3),
                'Spin gravity weakens toward the ring’s axis, so high ground is lighter than the shore.']] : []),
              ['Climate', cellValue(climateBrief)],
              ['Biome', cellValue(e.biome)],
              ...(e.biome_source ? [['Source', cellValue(e.biome_source)]] : []),
              ['Water', cellValue(waterBrief)],
              ['Nearest place', cellValue(nearestBrief)],
            ])}</section>`;
        elements.cellInspectorBody.innerHTML = `
          ${placeRow ? `<section class="cell-place" id="cell-section-place" tabindex="-1">
            <h4>${escapeHtml(t(civ.settlement.tier || 'Settlement'))} · ${escapeHtml(civ.settlement.name || '')}</h4>
            ${placeRow}</section>` : ''}
          <button type="button" class="text-btn" data-open-tab="chronicle" data-cell-chronicle data-i18n-attrs="title" title="Opens the Chronicle in Write">
            ${escapeHtml(t('Chronicle'))} · ${escapeHtml(Number.isFinite(state.chronicleYear)
              ? t('Year {year}', {year:state.chronicleYear}) : t('Timeline'))} ↗
          </button>
          ${summaryHtml}
          ${options.explainClimate ? climateExplanation : ''}
          ${cellGroup('why', 'Why here?', 'The evidence for what is here', renderWhyHere(data), groups)}
          ${cellGroup('terrain', 'Terrain', 'Ground, plate, soil, ice history and resources', `
          <section id="cell-section-ground" tabindex="-1"><h4 data-i18n="Ground &amp; plate">Ground &amp; plate</h4>${cellRows([
            ...(nr.name || nr.label ? [
              ['Natural region', naturalRegionValue],
              ['Region type', cellValue(nr.label)],
              ['Region area', cellMeasurement('area-km2', nr.area_km2, 0)],
              ['Regional relief', cellMeasurement('length-m', nr.relief_m, 0)],
            ] : []),
            [s.ice_thickness_m > 0 ? 'Ground under the ice' : elevationLabel, cellMeasurement('length-m', s.elevation_m, 0)],
            ...(s.ice_thickness_m > 0 ? [
              ['Ice surface', cellMeasurement('length-m', s.elevation_m + s.ice_thickness_m, 0)],
              ['Ice thickness', cellMeasurement('length-m', s.ice_thickness_m, 0),
                'The ice sheet stands this high above the ground; the air over it is measured at its surface.'],
            ] : []),
            ...(s.terrain_slope_m_m != null ? [[
              isWater ? 'Bed slope' : 'Ground slope',
              cellValue(s.terrain_slope_m_m * 100, '%', 3),
              'Steepest descent between neighbouring ground samples. Depends on map resolution; underwater values describe the bed.',
            ]] : []),
            ['Plate', cellValue(s.plate_id == null ? null : `#${s.plate_id + 1}`)],
            ['Boundary', cellValue(s.boundary?.name)],
            ['Crust', s.continental_crust ? 'Continental' : 'Oceanic'],
          ])}${typeof context.geositesNear === 'function' ? '<div class="cell-deposits" data-cell-geosites></div>' : ''}${!isWater && e.dunes?.text ? `<p class="cell-grid-note" data-cell-dunes="${escapeHtml(e.dunes.type)}">${escapeHtml(e.dunes.text)}</p>` : ''}</section>
          <section id="cell-section-soil" tabindex="-1"><h4>${escapeHtml(isWater ? t('Underlying geology') : t('Soil & substrate'))}</h4>${cellRows([
            ...(!isWater ? [['Soil', cellValue(sg.soil)]] : []),
            ['Bedrock', cellValue(sg.bedrock)],
            ...(!isWater ? [
              ['Profile depth', cellMeasurement('length-m', sg.soil_depth_m, 2)],
              ['Fertility', cellValue(sg.fertility == null ? null : sg.fertility * 100, '%', 0)],
              ['Rockiness', cellValue(sg.rockiness == null ? null : sg.rockiness * 100, '%', 0)],
              ['Free drainage', cellValue(sg.drainage == null ? null : sg.drainage * 100, '%', 0)],
              ['Organic carbon', cellValue(sg.organic_carbon == null ? null : sg.organic_carbon * 100, '%', 0)],
            ] : []),
            ['Surface-parent crust age', cellValue(sg.surface_crust_age_myr, ' Myr', 0)],
            ['Flood-basalt intensity', cellValue(sg.flood_basalt_intensity, '', 3)],
          ])}${typeof context.mountRockEditor === 'function' ? '<div data-cell-rock-editor></div>' : ''}${isWater ? '<p class="cell-grid-note" data-i18n="Bedrock and crust describe the substrate beneath the water. Terrestrial soil readings do not apply here.">Bedrock and crust describe the substrate beneath the water. Terrestrial soil readings do not apply here.</p>' : ''}</section>
          <section id="cell-section-glacial" tabindex="-1"><h4 data-i18n="Glacial history">Glacial history</h4>${cellRows([
            ['Legacy strength', cellValue(gh.legacy_intensity == null ? null : gh.legacy_intensity * 100, '%', 0)],
            ['Maximum ice', cellMeasurement('length-m', gh.maximum_ice_thickness_m, 0)],
            ['Terrain scoured', cellMeasurement('length-m', gh.erosion_m, 1)],
            ['Till deposited', cellMeasurement('length-m', gh.deposition_m, 1)],
            ['Small-lake density', cellMeasurement('density-per-10000-km2', gh.subgrid_lakes_per_10000_km2, 1)],
          ])}</section>
          <section id="cell-section-resources" tabindex="-1"><h4 data-i18n="Geological resources">Geological resources</h4>${cellRows([
            ['Primary province', cellValue(gr.primary)],
            ['Prospectivity', cellValue(gr.prospectivity == null ? null : gr.prospectivity * 100, '%', 0)],
            ['Hydrocarbons', cellValue(gr.potentials?.hydrocarbons == null ? null : gr.potentials.hydrocarbons * 100, '%', 0)],
            ['Iron', cellValue(gr.potentials?.iron == null ? null : gr.potentials.iron * 100, '%', 0)],
            ['Copper / base metals', cellValue(gr.potentials?.copper == null ? null : gr.potentials.copper * 100, '%', 0)],
            ['Precious metals', cellValue(gr.potentials?.precious_metals == null ? null : gr.potentials.precious_metals * 100, '%', 0)],
            ['Salt / evaporites', cellValue(gr.potentials?.evaporites == null ? null : gr.potentials.evaporites * 100, '%', 0)],
          ])}<p class="cell-grid-note" data-i18n="Prospectivity estimates favourable geology; it is not a proven reserve.">Prospectivity estimates favourable geology; it is not a proven reserve.</p>${typeof context.depositsNear === 'function' ? '<div class="cell-deposits" data-cell-deposits><p class="cell-grid-note" data-i18n="Looking for named deposits nearby…">Looking for named deposits nearby…</p></div>' : ''}</section>`, groups)}
          <section id="cell-section-station" tabindex="-1"><h4 data-i18n="Weather station">Weather station</h4><div data-cell-station><p class="cell-grid-note" data-i18n="Reading the station…">Reading the station…</p></div></section>
          ${cellGroup('climate', 'Climate', 'Temperature, rain, light and hazards', `
          <section id="cell-section-climate" tabindex="-1"><h4 data-i18n="Climate">Climate</h4>${cellRows([
            ...(!isWater ? [['Köppen climate', cellValue(c.koppen?.code ? `${c.koppen.code} · ${c.koppen.name}` : null)]] : []),
            ...(s.water_body === 'ocean' ? [['Sea ice', cellValue(c.sea_ice?.name)],
              ['Current strength', cellValue(c.current_speed, ' relative', 2)]] : []),
            ['Annual temperature', cellMeasurement('temperature-c', c.temperature_annual_c, 1)],
            ['Warmest / coldest', cellMeasurementRange('temperature-c', [c.temperature_warmest_c, c.temperature_coldest_c], 1)],
            ['Annual rain', cellMeasurement('precipitation-mm', c.precipitation_annual_mm, currentUnits() === 'imperial' ? 1 : 0)],
            ['Ice cover', cellValue(c.ice_fraction == null ? null : c.ice_fraction * 100, '%', 1)],
            ...(c.fixed_light ? fixedLightRows(c.fixed_light, !isWater && Boolean(c.ground)) : []),
            ...(!isWater && c.ground ? groundRows(c.ground) : []),
            ...(!isWater && c.ground_status?.status === 'unavailable' ? [['Ground underfoot', cellValue(c.ground_status.note)]] : []),
          ])}${isWater ? '<p class="cell-grid-note" data-i18n="This is a water surface. Land climate classes and forest canopy do not apply.">This is a water surface. Land climate classes and forest canopy do not apply.</p>' : ''}${!isWater && c.ground?.note ? `<p class="cell-grid-note">${escapeHtml(c.ground.note)}</p>` : ''}${placeClimateButtons()}</section>
          ${hazards.length ? `<section id="cell-section-hazards" tabindex="-1"><h4 data-i18n="Hazards &amp; weather">Hazards &amp; weather</h4>${cellRows(hazards)}</section>` : ''}`, groups)}
          ${cellGroup('water', 'Water', 'Rivers, lakes, groundwater and runoff', `
          <section id="cell-section-water" tabindex="-1"><h4 data-i18n="Water">Water</h4>${cellRows([
            ['Drainage area', cellMeasurement('area-km2', h.drainage_km2, 0)],
            ['Watershed', cellValue(h.drainage_basin_id == null ? null : `#${h.drainage_basin_id}`)],
            ['Feature', cellValue([h.river && 'River', h.delta && 'Delta plain', h.lake && 'Lake', h.salt_pan && 'Salt pan'].filter(Boolean).join(', ') || 'None')],
            ...(h.river && h.named_river?.name ? [['Named river', cellValue(`${h.named_river.name} (${h.named_river.river_id})`)]] : []),
            ['River regime', cellValue(h.river ? h.river_regime : null)],
            ['Stream order', cellValue(h.river && h.stream_order ? h.stream_order : null)],
            ['Channel form', cellValue(h.river ? h.channel_morphology : null)],
            ['Mean / low / peak flow', cellMeasurementRange('flow-m3s', [h.mean_discharge_m3s, h.minimum_discharge_m3s, h.peak_discharge_m3s], 2)],
            ['Bankfull width / depth', !h.river ? cellValue(null) : cellMeasurementRange('length-m', [h.bankfull_width_m, h.bankfull_depth_m], 1)],
            ['Floodplain width', h.river ? cellMeasurement('distance-km', h.floodplain_width_km, 2) : cellValue(null)],
            ['Lake regime', (h.lake || h.salt_pan) ? cellValue(h.lake_regime?.replaceAll('_', ' ')) : cellValue(null)],
            ['Lake depth', (h.lake || h.salt_pan) ? cellMeasurement('length-m', h.lake_depth_m, 1) : cellValue(null)],
            ['Solved outlet', (h.lake || h.salt_pan) ? (h.lake_outlet ? 'This cell' : 'Elsewhere or closed') : cellValue(null)],
            ...(h.lake_budget ? [
              ['Water arriving', cellMeasurement('flow-m3s', h.lake_budget.inflow_m3s, 2)],
              ['Rain on the water', cellMeasurement('flow-m3s', h.lake_budget.direct_rain_m3s, 2)],
              ['Evaporation and seepage', cellMeasurement('flow-m3s', h.lake_budget.evaporation_m3s == null ? null : h.lake_budget.evaporation_m3s + (h.lake_budget.seepage_m3s ?? 0), 2)],
              ['Overflow at the rim', h.lake_budget.spills ? cellMeasurement('flow-m3s', h.lake_budget.outflow_m3s, 2) : 'None: losses use its water'],
            ] : []),
            ...([1, 2, 3].includes(h.terrain_repair_model) ? [
              ['Drainage terrain change', h.terrain_repair_m == null ? cellValue(null) : h.terrain_repair_m === 0 ? 'Unchanged' : `${t(h.terrain_repair_m > 0 ? 'Raised' : 'Lowered')} ${cellMeasurement('length-m', Math.abs(h.terrain_repair_m), 2)}`],
              ['Drainage protection', h.terrain_repair_protected == null ? cellValue(null) : h.terrain_repair_protected ? 'Protected ground' : 'Not protected'],
            ] : []),
            [tidalLabel, tidalValue],
          ])}${h.closed_hollow ? `<p class="cell-grid-note" data-cell-hollow="${escapeHtml(h.closed_hollow.kind || '')}">${hollowNote(h.closed_hollow)}</p>` : ''}${(h.lake || h.salt_pan) ? `<p class="cell-grid-note" data-cell-lake-model>${h.lake_flow_model === 2 ? t('Settled level: the hollow fills until evaporation and seepage use its inflow, then spills at its rim when full. An annual estimate, not a seasonal drying forecast.') : h.lake_flow_model === 1 ? t('Lake inflow and releases use both downstream flow branches. Level and residence time are scenario estimates, not a seasonal drying forecast.') : t('This saved lake predates distributed-flow accounting evidence. Its level and regime are scenario estimates.')}</p>` : ''}${h.channel_form_note ? `<p class="cell-grid-note" data-cell-channel-form>${escapeHtml(h.channel_form_note)}</p>` : ''}${h.delta?.text ? `<p class="cell-grid-note" data-cell-delta="${escapeHtml(h.delta.river_id || '')}">${escapeHtml(h.delta.text)}</p>` : ''}${h.irrigation?.text ? `<p class="cell-grid-note" data-cell-irrigation="${escapeHtml(h.irrigation.kind || '')}">${escapeHtml(h.irrigation.text)}</p>` : ''}${hasTidalEstimate ? '<p class="cell-grid-note" data-i18n="Tides are a regional estimate from orbital forcing and coastal amplification, not a local tide table.">Tides are a regional estimate from orbital forcing and coastal amplification, not a local tide table.</p>' : ''}</section>
          <section id="cell-section-runoff" tabindex="-1"><h4 data-i18n="Runoff &amp; storage">Runoff &amp; storage</h4>${cellRows([
            ['Aquifer', cellValue(h.aquifer?.id ? h.aquifer.id.toUpperCase().replace('_', '-') : null)],
            ['Recharge status', cellValue(h.aquifer ? (h.aquifer.renewable === true ? 'Renewable' : h.aquifer.renewable === false ? 'Fossil' : 'Unknown') : null)],
            ['Water-table depth', cellMeasurement('length-m', h.depth_to_water_m, 1)],
            ['Saturated thickness', cellMeasurement('length-m', h.aquifer_thickness_m, 1)],
            ['Stored water', cellMeasurement('volume-km3', h.aquifer?.stored_water_km3, 2)],
            ['Estimated well yield', cellMeasurement('volume-m3-day', h.aquifer?.estimated_well_yield_m3_day, 1)],
            ['Arid settlement support', h.aquifer?.supports_arid_settlement ? 'Yes' : cellValue(h.aquifer ? 'No' : null)],
            ['Annual runoff', cellMeasurement('precipitation-mm', h.runoff_annual_mm, currentUnits() === 'imperial' ? 1 : 0)],
            ['Seasonal runoff', cellMeasurementRange('precipitation-mm', [h.seasonal_runoff_mm?.midwinter, h.seasonal_runoff_mm?.spring, h.seasonal_runoff_mm?.midsummer, h.seasonal_runoff_mm?.autumn], currentUnits() === 'imperial' ? 1 : 0)],
            ['Seasonal discharge', cellMeasurementRange('flow-m3s', [h.seasonal_discharge_m3s?.midwinter, h.seasonal_discharge_m3s?.spring, h.seasonal_discharge_m3s?.midsummer, h.seasonal_discharge_m3s?.autumn], 2)],
            ['End-of-year snow storage', cellMeasurement('precipitation-mm', h.snowpack_mm, currentUnits() === 'imperial' ? 1 : 0)],
            ...(h.snow_accumulation_mm_yr == null ? [] : [['Annual snow accumulation', cellMeasurement('precipitation-mm', h.snow_accumulation_mm_yr, currentUnits() === 'imperial' ? 1 : 0)]]),
            ['Melt input / runoff', cellValue(h.snowmelt_fraction, '×', 2)],
            ...(h.soil_water ? soilWaterRows(h.soil_water) : []),
            ['Groundwater storage', cellMeasurement('precipitation-mm', h.groundwater_storage_mm, currentUnits() === 'imperial' ? 1 : 0)],
            ['Substrate permeability', cellValue(h.substrate_permeability == null ? null : h.substrate_permeability * 100, '%', 0)],
            ['Permafrost', cellValue(h.permafrost_fraction == null ? null : h.permafrost_fraction * 100, '%', 0)],
          ])}<p class="cell-grid-note" data-i18n="Seasonal values are midwinter / spring / midsummer / autumn. Positive snow accumulation remains in storage; it is not a repeating annual snowpack or a glacier-age estimate.">Seasonal values are midwinter / spring / midsummer / autumn. Positive snow accumulation remains in storage; it is not a repeating annual snowpack or a glacier-age estimate.</p></section>`, groups)}
          ${cellGroup('life', 'Life', 'Biome, canopy and wild life', `
          <section id="cell-section-life" tabindex="-1"><h4 data-i18n="Life">Life</h4>${cellRows([
            ['Biome', cellValue(e.biome)],
            ...(e.biome_source ? [['Source', cellValue(e.biome_source)]] : []),
            ...(s.water_body === 'ocean' ? [['Marine zone', cellValue(c.marine_zone?.name)]] : []),
            ...(!isWater ? [['Canopy', cellValue(e.canopy_fraction == null ? null : e.canopy_fraction * 100, '%', 0)]] : []),
            ...(!isWater && e.biogeographic_realm?.name ? [
              ['Realm of wild life', cellValue(e.biogeographic_realm.name)],
              ['Found nowhere else', cellValue(e.biogeographic_realm.endemism == null ? null : e.biogeographic_realm.endemism * 100, '%', 0)],
            ] : []),
          ])}${data.species?.line ? `<p class="cell-grid-note" data-cell-species>${escapeHtml(data.species.line)}</p>` : ''}${!isWater && e.grassland?.why ? `<p class="cell-grid-note" data-cell-grassland="${escapeHtml(e.grassland.kind)}">${escapeHtml(e.grassland.why)}</p>` : ''}${!isWater && e.own_biome?.why ? `<p class="cell-grid-note" data-cell-own-biome="${escapeHtml(e.own_biome.kind)}">${escapeHtml(e.own_biome.why)}${e.own_biome.description ? ` ${escapeHtml(e.own_biome.description)}` : ''}</p>` : ''}${!isWater && e.wetland?.why ? `<p class="cell-grid-note" data-cell-wetland="${escapeHtml(e.wetland.kind)}">${escapeHtml(e.wetland.why)}</p>` : ''}${!isWater && e.biogeographic_realm?.text ? `<p class="cell-grid-note" data-cell-bio-realm="${escapeHtml(String(e.biogeographic_realm.id))}">${escapeHtml(e.biogeographic_realm.text)}</p>` : ''}</section>`, groups)}
          ${cellGroup('story', 'Story', 'Realm, settlements, farming and the dossier', `
          <section id="cell-section-story" tabindex="-1"><h4 data-i18n="Story layer">Story layer</h4>${cellRows([
            ...(civ.settlement ? [[
              civ.settlement.tier || 'Settlement',
              renameControl(
                civ.settlement.name, civ.settlement.name_entity_id),
            ]] : []),
            ['Realm', renameControl(civ.realm, civ.realm_entity_id)],
            ['Settlement fit', cellValue(civ.settlement_suitability == null ? null : civ.settlement_suitability * 100, '%', 0)],
            ...(d ? [
              ['Wild crop ancestors', cellValue(d.wild_crop_count)],
              ['Farming package strength', cellValue(d.farming_potential == null ? null : d.farming_potential * 100, '%', 0)],
              ['Settlement influence', d.influenced_settlement ? 'Used for this world' : 'Reference only'],
              ['First farming source', cellValue(d.first_origin?.number ? `Cradle #${d.first_origin.number}` : 'Outside modelled spread')],
              ...(d.local_cradle?.number ? [
                ['This cell', `Agricultural cradle #${d.local_cradle.number}`],
              ] : []),
              ['Founder crops', cellValue((d.local_cradle || d.first_origin)?.founder_crops?.join(', '))],
            ] : []),
            ['Fantasy intensity', cellValue(f.intensity == null ? null : f.intensity * 100, '%', 0)],
            ...(gazetteerLinks.length ? [['Read the dossier', gazetteerLinks.join(' ')]] : []),
          ])}${d ? '<p class="cell-grid-note" data-i18n="First farming source is spread ancestry; numbered cradle cells are the modelled origins.">First farming source is spread ancestry; numbered cradle cells are the modelled origins.</p>' : ''}${gazetteerLinks.length ? '<p class="cell-grid-note" data-i18n="The gazetteer gathers everything the world knows about a name: seasons, people, roads, and story material.">The gazetteer gathers everything the world knows about a name: seasons, people, roads, and story material.</p>' : ''}</section>`, groups)}
          ${options.explainClimate ? '' : climateExplanation}
          <p class="cell-grid-note">${escapeHtml(worldShape() === 'globe'
            ? t('Square {row}, {column} of the world grid · centre {latitude}, {longitude}', {
            row: data.coordinates.row + 1, column: data.coordinates.column + 1,
            latitude: `${decimalText(Math.abs(data.coordinates.cell_center_latitude).toFixed(2))}°${data.coordinates.cell_center_latitude >= 0 ? 'N' : 'S'}`,
            longitude: `${decimalText(Math.abs(data.coordinates.cell_center_longitude).toFixed(2))}°${data.coordinates.cell_center_longitude >= 0 ? 'E' : 'W'}`,
          })
            : t('Square {row}, {column} of the world grid · centre {place}', {
            row: data.coordinates.row + 1, column: data.coordinates.column + 1,
            place: placeText(data.coordinates.cell_center_latitude, data.coordinates.cell_center_longitude),
          }))}</p>`;
      }

      /* A large unexplained rainfall surplus, said in plain words when the
         saved moisture tracers account for it, and the map that shows where
         the moisture came from. The server decides when it is worth saying
         (world/climate_explain.py rain_source_note); nothing is computed here. */
      function rainSourceNote(note) {
        const reasons = (note?.reasons || []).map(reason => {
          const percent = Math.round((reason.share || 0) * 100);
          if (reason.source === 'recycled') {
            return t("Most of this rain is recycled: {percent}% of it evaporated from the land the air crossed, not from the sea. The causes above count only the sea's supply, so the rest is left unexplained.", { percent });
          }
          if (reason.source === 'unresolved') {
            return t("{percent}% of this rain has no traced source: the moisture model could not follow it back to a sea or to land. That is a limit of the model's accounting, not proof that the place could not be this wet.", { percent });
          }
          return '';
        }).filter(Boolean);
        if (!reasons.length) return '';
        const view = (state.mapCatalog || []).find(row => row.id === note.view);
        /* Rain both recycled and untraced gets a door to each share: the
           map's "recycled" and "unresolved" layers are the reasons' keys. */
        const traced = (note.reasons || []).filter(reason =>
          ['recycled', 'unresolved'].includes(reason.source));
        const button = (variant, label) => `<button type="button" class="btn btn-ghost btn-sm cell-why-next-link"
               data-cell-trace-moisture="${escapeHtml(view.id)}"
               data-cell-trace-variant="${escapeHtml(variant || '')}">${escapeHtml(label)}</button>`;
        const link = !view?.available ? ''
          : traced.length > 1
            ? traced.map(reason => button(reason.source, reason.source === 'recycled'
              ? t('Trace the recycled moisture') : t('Trace the untraced moisture'))).join('')
            : button(note.variant, t('Trace where this moisture comes from'));
        return `<div class="cell-why-next" data-cell-rain-source>
            <span class="cell-why-next-kicker">${escapeHtml(t('Why so much is unexplained'))}</span>
            ${reasons.map(text => `<p>${escapeHtml(text)}</p>`).join('')}
            ${link}
          </div>`;
      }

      // The four ways an author asks to change a place, and the tool each
      // lever opens: the Climate panel or the Sculptor.
      const LEVER_KINDS = Object.freeze([
        ['wetter', 'Wetter'], ['drier', 'Drier'], ['warmer', 'Warmer'], ['colder', 'Colder'],
      ]);
      const LEVER_TOOLS = Object.freeze({
        climate: ['btn-climate-lab', 'Open the Climate panel'],
        sculpt: ['btn-open-sculptor', 'Open Sculpt'],
      });

      /* "What would change this place": one direction at a time, each lever
         a sentence with the tool that does it (world/climate_explain.levers). */
      function renderLevers(levers, chosen = 'wetter') {
        if (!levers || !LEVER_KINDS.some(([kind]) => levers[kind]?.length)) return '';
        const list = (levers[chosen] || []).map(lever => {
          const tool = LEVER_TOOLS[lever.tool];
          return `<li><span>${escapeHtml(lever.text)}</span>${tool
            ? ` <button type="button" class="text-btn" data-lever-tool="${escapeHtml(tool[0])}">${escapeHtml(t(tool[1]))}</button>` : ''}</li>`;
        }).join('');
        return `<div class="cell-why-block cell-levers" data-cell-levers>
            <div class="cell-reading cell-why-head"><span>${escapeHtml(t('What would change this place'))}</span></div>
            <div class="cell-lever-kinds" role="group" aria-label="${escapeHtml(t('Make this place'))}">${LEVER_KINDS.map(([kind, label]) =>
              `<button type="button" class="btn btn-ghost btn-sm" data-lever-kind="${kind}" aria-pressed="${kind === chosen}">${escapeHtml(t(label))}</button>`).join('')}</div>
            <ul class="cell-lever-list">${list}</ul>
          </div>`;
      }

      function wireLevers(target, levers) {
        const host = target.querySelector?.('[data-cell-levers]');
        if (!host) return;
        // The block is redrawn on each choice; one handler on the target.
        target.onclick = (event) => {
          const kind = event.target?.closest?.('[data-lever-kind]')?.dataset.leverKind;
          if (kind) {
            const block = target.querySelector?.('[data-cell-levers]');
            if (block) block.outerHTML = renderLevers(levers, kind);
            target.querySelector?.(`[data-lever-kind="${kind}"]`)?.focus?.();
            return;
          }
          const tool = event.target?.closest?.('[data-lever-tool]')?.dataset.leverTool;
          if (tool) doc.getElementById?.(tool)?.click?.();
        };
      }

      /* The explanation in two sentences, before its figures: how this place
         differs from its latitude and the cause that does most of it. */
      // A cause as the short reading says it ("because of its height").
      const PLAIN_CAUSES = Object.freeze({
        elevation: 'its height',
        continentality: 'its distance from the sea',
        'distance from the sea': 'its distance from the sea',
        'upwind fetch': 'how much sea the wind crosses on its way here',
        'orographic lift': 'the air climbing on its way here',
        'rain shadow': 'high ground upwind, a rain shadow',
        'ocean current': 'the sea the wind crosses, warmer or cooler than its latitude',
      });
      const plainCause = term => (PLAIN_CAUSES[term.id] ? t(PLAIN_CAUSES[term.id]) : term.cause);

      function inShort(data) {
        // A disc's baseline is a ring round its hub; a flat sheet has bands
        // across it. Neither is a latitude.
        if (data.disc || worldShape() !== 'globe') return '';
        const lines = [];
        const leading = block => (block?.attribution || [])
          .slice().sort((a, b) => Math.abs(b.effect) - Math.abs(a.effect))[0] || null;
        const temperature = data.temperature;
        if (temperature && Number.isFinite(temperature.value) && Number.isFinite(temperature.latitude_average)) {
          const gap = temperature.value - temperature.latitude_average;
          const cause = leading(temperature);
          const degrees = displayMetricUnit(Math.abs(gap), temperature.unit, 1, { delta: true });
          if (Math.abs(gap) < 1) {
            lines.push(t('This place is about as warm as the average for its latitude.'));
          } else if (cause && Math.abs(cause.effect) >= 0.5 && Math.sign(cause.effect) === Math.sign(gap)) {
            lines.push(t(gap > 0 ? 'This place is {degrees} warmer than the average for its latitude, most of all because of {cause}.'
              : 'This place is {degrees} colder than the average for its latitude, most of all because of {cause}.',
            { degrees, cause: plainCause(cause) }));
          } else {
            lines.push(t(gap > 0 ? 'This place is {degrees} warmer than the average for its latitude.'
              : 'This place is {degrees} colder than the average for its latitude.', { degrees }));
          }
        }
        const rain = data.precipitation;
        if (rain && Number.isFinite(rain.value) && rain.latitude_average > 0) {
          const ratio = rain.value / rain.latitude_average;
          const cause = leading(rain);
          const share = Math.round(Math.abs(ratio - 1) * 100);
          if (share < 15) {
            lines.push(t('It gets about the rain usual for its latitude.'));
          } else if (cause && Math.sign(cause.effect) === Math.sign(ratio - 1)) {
            lines.push(t(ratio > 1 ? 'It gets {percent}% more rain than usual for its latitude, most of all because of {cause}.'
              : 'It gets {percent}% less rain than usual for its latitude, most of all because of {cause}.',
            { percent: share, cause: plainCause(cause) }));
          } else {
            lines.push(t(ratio > 1 ? 'It gets {percent}% more rain than usual for its latitude.'
              : 'It gets {percent}% less rain than usual for its latitude.', { percent: share }));
          }
        }
        return lines.length ? `<p class="cell-why-short" data-keep-note>${escapeHtml(lines.join(' '))}</p>` : '';
      }

      // An attribution that hid its residual would be a story rather than a
      // measurement, so every block preserves both fitted causes and residual.
      function renderClimateWhy(target, data) {
        data = sayAll(data);
        const block = key => {
          const b = data[key];
          if (!b) return '';
          const valueIsDelta = key === 'seasonality';
          const reading = (value, delta = false, sign = false) =>
            displayMetricUnit(value, b.unit, 1, {
              delta: delta || valueIsDelta,
              sign,
            });
          // What a cause does, in words: "734 mm drier" rather than a
          // signed "-734 mm" that read as a negative amount of the cause.
          const COMPARED = { precipitation: ['{amount} wetter', '{amount} drier'],
            temperature: ['{amount} warmer', '{amount} colder'] };
          const effect = value => (COMPARED[key]
            ? t(COMPARED[key][value < 0 ? 1 : 0], { amount: reading(Math.abs(value), true) })
            : reading(value, true, true));
          const terms = (b.attribution || []).map(term => `
            <div class="cell-reading" title="${escapeHtml(term.note || '')}">
              <span>${escapeHtml(term.cause)}</span>
              <strong>${escapeHtml(effect(term.effect))}</strong>
            </div>`).join('');
          const fit = b.fit || {};
          const percent = Math.round((fit.r_squared || 0) * 100);
          return `
            <div class="cell-why-block">
              <div class="cell-reading cell-why-head">
                <span>${escapeHtml(b.label)}</span>
                <strong>${escapeHtml(reading(b.value))}</strong>
              </div>
              <div class="cell-reading cell-why-base">
                ${data.disc || worldShape() === 'disc' ? `<span data-i18n="average for this distance from the hub">${escapeHtml(t('average for this distance from the hub'))}</span>`
                  : worldShape() === 'flat' ? `<span data-i18n="average for this band of the sheet">${escapeHtml(t('average for this band of the sheet'))}</span>`
                  : '<span data-i18n="average for this latitude">average for this latitude</span>'}
                <strong>${escapeHtml(reading(b.latitude_average))}</strong>
              </div>
              ${terms}
              <div class="cell-reading cell-why-residual">
                <span data-i18n="unexplained">unexplained</span>
                <strong>${escapeHtml(reading(b.unexplained, true, true))}</strong>
              </div>
              <p class="cell-grid-note">${escapeHtml(percent < 40
                ? t("These causes account for {percent}% of the variation across this world's land. Most of it lies elsewhere — treat the figures above as partial.", { percent })
                : t("These causes account for {percent}% of the variation across this world's land.", { percent }))}</p>
            </div>`;
        };
        target.innerHTML = '<h4 data-i18n="Why is the climate here?">Why is the climate here?</h4>'
          + inShort(data)
          + block('temperature') + block('precipitation')
          + rainSourceNote(data.precipitation?.source_note)
          + block('seasonality')
          + renderLevers(data.levers)
          + '<div id="cell-why-extra"></div>'
          + `<p class="cell-grid-note">${escapeHtml(data.method || '')}</p>`;
        const lab = doc.createElement?.('button');
        if (lab) {
          lab.type = 'button';
          lab.className = 'text-btn';
          lab.textContent = t('Open Climate Lab');
          lab.dataset.tip = t('Read the climate');
          lab.addEventListener('click', () => doc.getElementById('btn-climate-lab')?.click());
          target.append(lab);
        }
        wireLevers(target, data.levers);
      }

      function renderClimateContext(target, path, profile) {
        if (!target) return;
        const rows = [];
        const location = site => worldShape() === 'globe'
          ? `${decimalText(Math.abs(site.latitude_deg).toFixed(1))}°${site.latitude_deg >= 0 ? 'N' : 'S'} · `
            + `${decimalText(Math.abs(site.longitude_deg).toFixed(1))}°${site.longitude_deg >= 0 ? 'E' : 'W'}`
          : placeText(site.latitude_deg, site.longitude_deg);
        const rainDepth = value => displayUnit('precipitation-mm', value, currentUnits() === 'imperial' ? 2 : 1);
        const reading = (label, value) => `<div class="cell-reading"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`;
        const sources = path?.source_accounting?.source_mm;
        if (sources) {
          rows.push(`<h5>${escapeHtml(t('Annual rain by source'))}</h5>`);
          rows.push(reading(t('From ocean evaporation'), rainDepth(sources.ocean)));
          rows.push(reading(t('From water recycled over land'), rainDepth(sources.recycled)));
          rows.push(reading(t('Source unresolved'), rainDepth(sources.unresolved)));
        } else if (path?.source_accounting) {
          rows.push(`<p class="cell-grid-note">${escapeHtml(t('This map has no saved rain-source measurements.'))}</p>`);
        }
        if (path && path.available) {
          rows.push(`<div class="cell-reading"><span data-i18n="air arrives from">air arrives from</span>
            <strong>${escapeHtml(t('{bearing}° at {speed}', { bearing: Math.round(path.from_bearing_deg), speed: displayUnit('wind-ms', path.wind_speed_ms, 1) }))}</strong></div>`);
          rows.push(`<div class="cell-reading"><span data-i18n="crossed water">crossed water</span>
            <strong>${escapeHtml(t('{percent}% of the way', { percent: Math.round((path.ocean_fetch_share || 0) * 100) }))}</strong></div>`);
          if (path.shortfall_mm != null && path.shortfall_mm > 1) {
            const peak = path.wettest_on_path_location;
            if (peak) rows.push(reading(t('Extra annual rain upwind at {coordinates}', { coordinates: location(peak) }), rainDepth(path.shortfall_mm)));
          }
          if (path.barrier_above_m > 1) {
            rows.push(`<div class="cell-reading"><span data-i18n="highest ground crossed">highest ground crossed</span>
              <strong>${escapeHtml(t('{height} above here', { height: displayUnit('length-m', path.barrier_above_m, 0) }))}</strong></div>`);
          }
        }
        if (path?.upwind_evaporation_sites?.length) {
          rows.push(`<h5>${escapeHtml(t('Possible sources along the wind path'))}</h5>`);
          rows.push(`<p class="cell-grid-note">${escapeHtml(t('These places have the strongest evaporation sampled over sea and land along the annual wind direction. Their contribution to this cell is unknown.'))}</p>`);
          for (const site of path.upwind_evaporation_sites) {
            const coordinates = location(site);
            const label = site.surface === 'ocean' ? t('Sea at {coordinates}', { coordinates }) : t('Land at {coordinates}', { coordinates });
            rows.push(reading(label, rainDepth(site.evaporation_mm)));
          }
        }
        const byHeight = profile && profile.by_elevation;
        if (byHeight && byHeight.measured_lapse_c_per_km != null) {
          rows.push(`<div class="cell-reading"
            title="${escapeHtml(byHeight.lapse_method || '')}">
            <span data-i18n="lapse rate measured here">lapse rate measured here</span>
            <strong>${escapeHtml(displayUnit('lapse-c-km', byHeight.measured_lapse_c_per_km, 2))}</strong></div>`);
          rows.push(`<div class="cell-reading"><span data-i18n="lapse rate configured">lapse rate configured</span>
            <strong>${escapeHtml(displayUnit('lapse-c-km', byHeight.configured_lapse_c_per_km, 2))}</strong></div>`);
        }
        if (!rows.length) return;
        target.innerHTML = `<div class="cell-why-block">
          <div class="cell-reading cell-why-head"><span data-i18n="Where the air came from">Where the air came from</span></div>
          ${rows.join('')}
        </div>`;
      }

      async function explainClimate(lat, lon) {
        const target = doc.getElementById?.('cell-why');
        if (!target || !state.activeWorldId) return;
        const worldId = state.activeWorldId;
        const version = ++explanationVersion;
        target.innerHTML = '<h4 data-i18n="Why is the climate here?">Why is the climate here?</h4>'
          + `<p class="cell-loading">${escapeHtml(t("Fitting this world's climate response…"))}</p>`;
        try {
          const base = `/api/worlds/${encodeURIComponent(worldId)}`;
          const query = `?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`;
          const response = await fetchRequest(`${base}/climate-why${query}`);
          const data = await response.json();
          if (version !== explanationVersion || state.activeWorldId !== worldId
              || doc.getElementById?.('cell-why') !== target) return;
          if (!response.ok) {
            throw new Error(data.error || t('could not explain this cell'));
          }
          renderClimateWhy(target, data);
          // Fetched after the attribution so the main answer appears at once.
          const [path, profile] = await Promise.all([
            fetchRequest(`${base}/climate-moisture-path${query}`)
              .then(responseValue => responseValue.json()).then(sayAll).catch(() => null),
            fetchRequest(`${base}/climate-profiles${query}`)
              .then(responseValue => responseValue.json()).then(sayAll).catch(() => null),
          ]);
          if (version !== explanationVersion || state.activeWorldId !== worldId
              || doc.getElementById?.('cell-why') !== target) return;
          renderClimateContext(
            doc.getElementById?.('cell-why-extra'), path, profile);
        } catch (error) {
          if (version !== explanationVersion || state.activeWorldId !== worldId
              || doc.getElementById?.('cell-why') !== target) return;
          target.innerHTML = '<h4 data-i18n="Why is the climate here?">Why is the climate here?</h4>'
            + `<p class="cell-error">${escapeHtml(error.message)}</p>`;
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        cellValue,
        cellMeasurement,
        cellMeasurementRange,
        cellRows,
        inspect,
        renderCell,
        renderWhyHere,
        renderWhyHereSelection,
        persistWhyHere,
        renderClimateWhy,
        renderClimateContext,
        explainClimate,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
