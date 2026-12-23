/* CartoVox active-world summary, provenance, and revision ownership. */
(function attachAtlasWorldDashboard(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldDashboard = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldDashboardModule() {
    'use strict';
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps en-US's own "2,000".
    const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const Ledger = typeof module !== 'undefined' && module.exports
      ? require('./brief-ledger.js') : globalThis.AtlasBriefLedger;
    const Formatting = typeof module !== 'undefined' && module.exports
      ? require('./formatting.js') : globalThis.AtlasFormatting;
    /* The seasons beside Earth (reality-check.js, TP-6), looked up when
       drawn: it is a sibling asset of the World workspace. */
    const realityCheck = () => (typeof module !== 'undefined' && module.exports
      ? require('./reality-check.js') : globalThis.AtlasRealityCheck);

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // A health check's words in the reader's language, from the message the
    // server saved beside its English (world/ui_text.py).
    const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say(sidecar, english) ?? english;
    // A whole answer whose records carry sidecars (the findings card), said.
    const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
    /* A revision's name in the reader's language: from the message saved
       beside it when it holds a name or a number ("Updated to 0.9.17"),
       else the fixed name itself is the message. */
    const revisionName = row => (row?.i18n?.label ? sayAll(row).label : row?.label ? t(row.label) : '');
    /* A said sentence whose {lead} words stand in bold: the sentence and its
       lead are each one message, escaped, then the lead is set in <b>. */
    const leadIn = (sentence, lead) => {
      const escape = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
      return escape(sentence).replace('{lead}', () => `<b>${escape(lead)}</b>`);
    };
    const checkText = (check, field) => say(check?.i18n?.[field], check?.[field]);
    /* A server reason ends its own sentence; the failure line ends it again
       ("...that request.. The active revision..."). */
    const clause = message => String(message ?? '').trim().replace(/[.\u2026]+$/u, '');
    const systemName = value => ({'Data integrity': t('Data integrity'), Terrain: t('Terrain'), Climate: t('Climate'),
      Ecology: t('Ecology'), Hydrology: t('Hydrology'), Civilization: t('Civilization'), Tectonics: t('Tectonics'),
      'Compared with Earth': t('Compared with Earth')})[value] || value;

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const elements = context.elements || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const value = context.value || (input => String(input ?? '—'));
      const displayUnit = context.displayUnit || ((_kind, input) => value(input));
      const logWarn = context.logWarn || (() => {});
      let initialized = false;
      let buildRecordVersion = 0;
      let renderedBuildRecord = null;
      let healthVersion = 0;
      let commandVersion = 0;
      /* "What this world means": the findings of the world on screen, kept
         per world and revision so redrawing the dashboard does not ask the
         server again. */
      let meaning = { key: '', data: null };
      let meaningVersion = 0;

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      /* Dashboard actions that ask the server something before a dialog or
         the build window can appear say so on the control that asked. Node
         tests have no window, so the task simply runs there. */
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      function actionControl(action) {
        return doc.querySelector?.(
          `#world-dashboard [data-ui-action="${action}"], `
          + `#world-build-record [data-ui-action="${action}"]`) || null;
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        doc.addEventListener?.('click', handleBuildRecordDisclosure);
        doc.defaultView?.addEventListener?.('atlas:interface-language-changed', sayAgain);
        return controller;
      }

      /* The whole overview again in the language the reader just chose: it
         is drawn with t() from the world it was given, which it keeps. */
      const shown = { id: null, world: null, revisionRows: null };
      function sayAgain() {
        if (shown.world && state.activeWorldId && shown.id === state.activeWorldId) render(shown.world);
        const host = node('world-build-record');
        if (host && host === renderedBuildRecord?.host) {
          host.innerHTML = renderBuildRecord(renderedBuildRecord.data);
        }
        sayMeaningAgain();
      }

      /* The findings card again in the language the reader just chose, from
         the read already held. */
      function sayMeaningAgain() {
        if (meaning.data && state.activeWorldId && meaning.key.startsWith(`${state.activeWorldId}:`)) fillMeaning(meaning.data);
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        buildRecordVersion += 1;
        healthVersion += 1;
        commandVersion += 1;
        meaningVersion += 1;
        clearTimeout(earthHeights.timer);
        earthHeights.timer = null;
        doc.removeEventListener?.('click', handleBuildRecordDisclosure);
        doc.defaultView?.removeEventListener?.('atlas:interface-language-changed', sayAgain);
      }

      /* Centre the map on the world's highest or deepest point. Where it
         is comes from the gazetteer, which finds it in the saved grid. */
      async function locateExtreme(which, control = null) {
        const worldId = state.activeWorldId;
        if (!worldId || !request || !['highest', 'deepest'].includes(which)) return false;
        try {
          // The gazetteer reads the saved grid to find the point; the chip
          // that asked spins meanwhile (it is a figure, not a label, so no
          // working text).
          const response = await trackWork(() => request(
            `/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(`extremes:${which}`)}`),
          { control, notice: false });
          if (!response.ok) return false;
          // Its name and depth in the reader's language (world/ui_text.py).
          const dossier = sayAll(await response.json());
          const where = dossier?.location;
          if (state.activeWorldId !== worldId || !where) return false;
          context.focusMap?.(Number(where.lat), Number(where.lon), {
            label: dossier.name || '', detail: dossier.subtitle || '',
            glyph: which === 'highest' ? '▲' : '▼',
          });
          return true;
        } catch (error) {
          logWarn(`Could not find the ${which} point`, error);
          return false;
        }
      }

      /* The card's findings, each a door to the decision map it was read
         from. The server measures them from the saved world
         (world/world_meaning.py); nothing here invents a number. */
      function meaningKey(world = {}) {
        return state.activeWorldId
          ? `${state.activeWorldId}:${world.active_revision || ''}` : '';
      }

      function renderMeaningFinding(finding) {
        const id = escapeHtml(finding.id);
        const place = finding.place || {};
        const why = finding.why || {};
        const mapLabel = finding.map?.label || finding.title;
        const where = place.name || t('this place');
        return `<li class="world-meaning-finding" data-meaning-id="${id}">
          <span class="world-meaning-kicker">${escapeHtml(finding.title)}</span>
          <span class="world-meaning-sentence">${escapeHtml(finding.sentence)}</span>
          ${finding.detail ? `<span class="world-meaning-detail">${escapeHtml(finding.detail)}</span>` : ''}
          <span class="world-meaning-actions">
            <button type="button" class="world-meaning-open" data-meaning-open="${id}"
                    title="${escapeHtml(t('Open {map} at {place}', { map: mapLabel, place: where }))}" data-i18n="Show on the map">Show on the map</button>
            <button type="button" class="world-meaning-why" data-meaning-why="${id}"
                    title="${escapeHtml(t('Open the cell inspector at {place}', { place: where }))}">${escapeHtml(why.label || t('Why here?'))}</button>
          </span>
        </li>`;
      }

      function fillMeaning(data) {
        const host = node('world-meaning');
        if (!host) return;
        // Its sentences in the reader's language (world/ui_text.py sidecars).
        const findings = Array.isArray(data?.findings) ? sayAll(data.findings) : [];
        if (!findings.length) {
          host.hidden = true;
          host.innerHTML = '';
          return;
        }
        host.innerHTML = `<h3 id="world-meaning-title" class="world-meaning-head" data-i18n="What this world means">What this world means</h3>
          <ol class="world-meaning-list">${findings.map(renderMeaningFinding).join('')}</ol>`;
        host.hidden = false;
      }

      async function loadMeaning(world = {}) {
        const key = meaningKey(world);
        if (!key || !node('world-meaning')) return null;
        if (meaning.key === key && meaning.data) {
          fillMeaning(meaning.data);
          return meaning.data;
        }
        const worldId = state.activeWorldId;
        const version = ++meaningVersion;
        if (!request) return null;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/meaning`);
          const data = response.ok ? await response.json() : null;
          if (version !== meaningVersion || state.activeWorldId !== worldId) return null;
          meaning = { key, data };
          fillMeaning(data);
          return data;
        } catch (error) {
          // The card is a doorway, not a requirement: without it the panel
          // is exactly what it was.
          logWarn('Could not read what this world means', error);
          if (version === meaningVersion) fillMeaning(null);
          return null;
        }
      }

      function meaningFinding(id) {
        // Said, so the map's marker names the place in the reader's language.
        const found = (meaning.data?.findings || []).find(row => row.id === id);
        return found ? sayAll(found) : null;
      }

      function handleBuildRecordDisclosure(event) {
        const heightsButton = event.target?.closest?.('[data-earth-heights-action]');
        if (heightsButton) {
          actOnEarthHeights(heightsButton.dataset.earthHeightsAction, heightsButton.dataset.earthHeightsPack);
          return;
        }
        const open = event.target?.closest?.('[data-meaning-open]');
        if (open) {
          const finding = meaningFinding(open.dataset.meaningOpen);
          if (finding) context.openWorldFinding?.(finding, { why: false });
          return;
        }
        const why = event.target?.closest?.('[data-meaning-why]');
        if (why) {
          const finding = meaningFinding(why.dataset.meaningWhy);
          if (finding) context.openWorldFinding?.(finding, { why: true });
          return;
        }
        const extreme = event.target?.closest?.('[data-world-extreme]');
        if (extreme) {
          locateExtreme(extreme.dataset.worldExtreme, extreme);
          return;
        }
        const randomButton = event.target?.closest?.('[data-reseed-random]');
        if (randomButton) {
          const input = randomButton.closest('[data-reseed-panel]')?.querySelector('[data-reseed-seed]');
          if (input) input.value = String(randomSeed());
          return;
        }
        const scopeChoice = event.target?.closest?.('.reseed-scope');
        if (scopeChoice) {
          scopeChoice.closest('[data-reseed-panel]')?.querySelectorAll?.('.reseed-scope')
            ?.forEach?.(choice => choice.classList.toggle(
              'is-selected', choice.querySelector('input')?.checked === true));
          return;
        }
        const summary = event.target?.closest?.('.build-record-panel > summary');
        if (!summary) return;
        const panel = summary.closest('.build-record-panel');
        if (panel.open) return;
        loadBuildRecord(state.activeWorldId);
      }

      function renderStats(stats = {}) {
        /* A figure the world has not measured yet says so, not "—" or 0. */
        const unsolved = t('Not solved yet');
        const solved = (input, text) => (input === null || input === undefined ? unsolved : text);
        // A share in the reader's own decimal mark (30,2 % in Polish).
        const share = (input, suffix) => value(Formatting?.localDecimal?.(input) ?? input, suffix);
        const disc = state.activeWorldData?.region_world?.disc;
        const onDisc = Boolean(disc && Number(disc.globe_radius_km) > 0);
        const chips = [
          { label: 'Continents', val: solved(stats.continent_count, value(stats.continent_count)) },
          { label: 'Largest landmass', val: solved(stats.largest_continent_mkm2, displayUnit('million-area-km2', stats.largest_continent_mkm2, 2)) },
          { label: 'Total land', val: solved(stats.land_fraction_pct, share(stats.land_fraction_pct, '%')) },
          { label: 'Usable belt', val: solved(stats.usable_land_pct, share(stats.usable_land_pct, '%')) },
          { label: onDisc ? 'Hub land' : 'Polar land', val: solved(stats.polar_land_pct, share(stats.polar_land_pct, '%')) },
          ...(onDisc ? [] : [{ label: 'North / south', val: solved(stats.northern_hemisphere_pct, share(stats.northern_hemisphere_pct, '% N')) }]),
          { label: 'Tallest peak', val: solved(stats.highest_peak_m, displayUnit('length-m', stats.highest_peak_m, 0)),
            locate: stats.highest_peak_m != null ? 'highest' : '' },
          { label: 'Deepest trench', val: solved(stats.deepest_trench_m, displayUnit('length-m', stats.deepest_trench_m, 0)),
            locate: stats.deepest_trench_m != null ? 'deepest' : '' },
        ];
        if (!elements.worldStatsStrip) return;
        /* The two extremes are buttons: a tester asked for "an easy way to
           locate the highest peak and deepest depth". */
        elements.worldStatsStrip.innerHTML = chips.map(chip => chip.locate
          ? `<button type="button" class="stat-cell stat-cell-locate" data-world-extreme="${chip.locate}"
                     title="${escapeHtml(chip.locate === 'highest' ? t('Show the highest point on the map')
                       : t('Show the deepest point on the map'))}">
               <span class="figure-label">${escapeHtml(t(chip.label))}</span>
               <span class="figure-value">${chip.val}</span>
               <span class="figure-action" data-i18n="Show on map">Show on map</span>
             </button>`
          : `<div class="stat-cell">
             <span class="figure-label">${escapeHtml(t(chip.label))}</span>
             <span class="figure-value">${chip.val}</span>
           </div>`
        ).join('')
          /* Every other record -- the most prominent peaks, the longest
             rivers, the hottest places, each realm's ground and residents --
             is in the World facts panel (world-facts.js opens it). */
          + `<button type="button" class="stat-cell stat-cell-locate" data-open-world-facts
                     title="Every record and statistic of this world, in tables" data-i18n-attrs="title">
               <span class="figure-label" data-i18n="More records">More records</span>
               <span class="figure-value" data-i18n="World facts">World facts</span>
               <span class="figure-action" data-i18n="Open the tables">Open the tables</span>
             </button>`
          /* The world beside Earth, figure by figure, in Sky & planet
             (sky-observatory.js), named as the dialog it opens. */
          + `<button type="button" class="stat-cell stat-cell-locate" data-open-planet-earth
                     title="This world's size, day, year, climate and moon beside Earth's" data-i18n-attrs="title">
               <span class="figure-label" data-i18n="Sky &amp; planet">Sky &amp; planet</span>
               <span class="figure-value" data-i18n="Compare">Compare</span>
               <span class="figure-action" data-i18n="Compared with Earth">Compared with Earth</span>
             </button>`;
      }

      /* A saved world re-counts its continents (world/metrics.py
         saved_continent_checks): what it measured, in words. */
      function savedCount(check) {
        const count = check?.value === null || check?.value === undefined
          ? NaN : Number(check.value);
        return Number.isFinite(count)
          ? `${count} major continent${count === 1 ? '' : 's'}` : String(check?.label ?? '');
      }

      function render(world = {}) {
        const panel = node('world-dashboard');
        if (!panel) return;
        const sameWorld = shown.id && shown.id === state.activeWorldId;
        const drawer = sameWorld ? node('world-context-panel') : null;
        const scrollTop = drawer?.scrollTop || 0;
        const picker = sameWorld ? panel.querySelector?.(':scope > details.revision-picker') : null;
        const openHealthSections = new Set(sameWorld ? Array.from(
          panel.querySelectorAll?.('.health-more[open]') || [], section => section.dataset.healthSection,
        ) : []);
        const buildPanel = sameWorld && shown.world?.active_revision === world.active_revision
          ? panel.querySelector?.(':scope > details.build-record-panel') : null;
        if (!buildPanel) renderedBuildRecord = null;
        shown.id = state.activeWorldId;
        shown.world = world;
        const rebuild = node('world-rebuild-settings');
        if (rebuild) {
          rebuild.hidden = !state.activeWorldId || !world.has_numerical_archive;
          const mode = node('world-rebuild-mode');
          const key = ({world: 'Saved world', terrain: 'Saved terrain'})[
            world.rebuild_preservation?.mode] || 'Original recipe';
          if (mode) { mode.dataset.i18n = key; mode.textContent = t(key); }
        }
        const manifest = world.manifest || {};
        const summary = world.summary || {};
        const preview = world.preview || {};
        const lore = world.lore || {};
        const registry = summary.name_registry || {};
        const audit = registry.audit || {};
        const projectHealth = manifest.health || {};
        /* A region world's overview describes its region, not its hidden
           host planet (world/region_worlds.py region_facts): no continents,
           no planet's realms row, no "You built a Sketch" for the planet the
           region was cut from, and no offer to rebuild that planet finer. */
        const regionWorld = world.region_world || null;
        const savedHealth = world.simulation_health || null;
        const simulationHealth = regionWorld && savedHealth ? {
          ...savedHealth,
          checks: (savedHealth.checks || []).filter(check => check?.id !== 'data.production_resolution'),
        } : savedHealth;
        const thesis = (world.brief || state.activeBrief || {}).thesis;
        const continentCount = (world.stats || {}).continent_count;
        const regionRows = regionWorld ? Helpers.regionFacts(regionWorld.facts, {
          say: t, number: value,
          unit: (kind, amount, digits) => displayUnit(kind, amount, digits),
        }).rows : [];
        const facts = regionWorld ? [] : preview.story_affordances || [
          continentCount === null || continentCount === undefined
            ? t('Continents are not solved yet.')
            : Number(continentCount) === 1 ? t('{count} major continent shapes the known world.', { count: value(continentCount) })
              : t('{count} major continents shape the known world.', { count: value(continentCount) }),
          lore.realms?.length
            ? t('{count} named realms share the land.', { count: lore.realms.length })
            : null,
          audit.total
            ? t('{count} names keep to their places through every rebuild.', { count: audit.total })
            : null,
        ].filter(Boolean);
        const warnings = [];
        const revisions = (manifest.revisions || []).slice().reverse().slice(0, 5);
        const atlasRender = summary.atlas_render || {};
        const atlasLater = Boolean(
          state.activeWorldId && atlasRender.available_later && !regionWorld
          && (atlasRender.deferred || []).length);
        const savedResolution = world.resolution || {};
        const bestDrawingAvailable = Boolean(
          state.activeWorldId && savedResolution.reduced
          && world.has_numerical_archive && !regionWorld);
        const simulationUpgradeAvailable = Boolean(
          state.activeWorldId && savedResolution.reduced
          && world.seed != null && !regionWorld);
        const bestDrawingEnabled = bestDrawingAvailable
          && context.bestMapDrawingsPreferred?.();
        /* The tier the world was last built at, as its own build record
           says (world/build_history.py), else as its grid says. A Full
           build with its plates deferred used to read "Quick world
           complete" here, whatever the author had chosen. */
        const lastBuild = (Array.isArray(manifest.builds) ? manifest.builds : [])
          .filter(row => Helpers?.BUILD_TIERS?.[row?.tier]).slice(-1)[0];
        const builtTier = lastBuild?.tier || (savedResolution.reduced ? 'quick' : 'full');
        const outputHeading = simulationUpgradeAvailable
          ? t('{tier} world · choose drawing quality or simulation detail', { tier: t(Helpers?.BUILD_TIERS?.[builtTier] || 'Quick') })
          : t('{tier} world complete · publication plates are optional', { tier: t(Helpers?.BUILD_TIERS?.[builtTier] || 'Full') });
        const bestDrawingWidth = Number(savedResolution.width || 0) * 4;
        const bestDrawingHeight = Number(savedResolution.height || 0) * 4;
        if (projectHealth.maps_stale) {
          const canRefreshAtlas = (summary.atlas_plates || []).some(
            plate => String(plate.variant || 'named') !== 'unlabelled'
              && String(plate.label_mode || 'full') !== 'none');
          warnings.push({
            title: t('Derived maps are stale'),
            detail: projectHealth.reason ? say(projectHealth.i18n?.reason, projectHealth.reason) : t('Some derived maps are stale.'),
            action: canRefreshAtlas
              ? { id: 'refresh-atlas-labels', label: t('Refresh atlas labels') }
              : null,
          });
        }
        /* One notice for a world another build made. A rebuild re-simulates
           from the seed, so a different generator moves the ground under the
           author's edits (world/build_stamp.py); settings the saved config
           lacked are part of the same story, so they are said inside it
           rather than as a second warning. */
        const migrationSummary = world.config_migration
          && !world.config_migration.is_current
          ? say(world.config_migration.i18n?.summary, String(world.config_migration.summary || '')) : '';
        /* Update to this version (world/version_update.py) says the same
           thing with the action that answers it, so it replaces the
           finding rather than repeating it. */
        const versionUpdate = (state.activeWorldId && world.version_update) || {};
        // The rebuild it offers settles an older settings schema too.
        const updateOffered = Boolean(versionUpdate.offer);
        if (updateOffered) {
          // Said once, with its action, by renderVersionUpdate.
        } else if (world.generator?.title) {
          warnings.push({
            title: checkText(world.generator, 'title'),
            detail: [checkText(world.generator, 'detail'), migrationSummary]
              .filter(Boolean).join(' '),
          });
        } else if (migrationSummary) {
          warnings.push({
            title: t('Saved with an older settings schema'),
            detail: `${migrationSummary} ${t('Re-simulating would use them.')}`,
          });
        }
        const briefReport = state.nationBriefReport;
        if (briefReport && !briefReport.settled) {
          const impossible = [
            ...(briefReport.realms || []).flatMap(realm =>
              (realm.findings || [])
                .filter(finding => finding.verdict === 'impossible')
                .map(finding => ({ ...finding, realm: realm.realm }))),
            ...(briefReport.brief_findings || [])
              .filter(finding => finding.verdict === 'impossible'),
          ];
          for (const finding of impossible.slice(0, 4)) {
            warnings.push({
              title: finding.realm ? t('Realm roster — {realm}', { realm: finding.realm }) : t('Realm roster'),
              detail: `${checkText(finding, 'detail')}${finding.remedy ? ` ${checkText(finding, 'remedy')}` : ''}`,
            });
          }
        }
        for (const check of state.climatePlausibility?.checks || []) {
          if (check.status === 'pass' || !check.locations?.length) continue;
          const place = check.locations[0];
          warnings.push({
            // Said from the message saved beside each English field.
            title: checkText(check, 'title'),
            detail: checkText(check, 'summary'),
            category: check.category || (check.status === 'error'
              ? 'health_failure' : 'plausibility_warning'),
            severity: check.severity || check.status || 'note',
            confidence: check.confidence || 'unknown',
            scoreEffect: Number(check.score_effect || 0),
            affectedCount: Number(check.affected_count ?? check.count ?? 0),
            affectedShare: Number(check.affected_share
              ?? check.share_of_land ?? 0),
            units: check.units || place.unit || null,
            evidence: check.evidence || {},
            caveat: (check.caveat ? checkText(check, 'caveat') : checkText(check, 'note')) || '',
            recommendedAction: check.recommended_action ? checkText(check, 'recommended_action') : '',
            // Its outlined place, whose ground it is on, and whether the
            // cell inspector can explain its worst cell (world/climate_lab.py).
            plausibilityId: check.id,
            place: check.place || null,
            ground: check.ground || null,
            explain: check.explain?.kind === 'climate',
            location: {
              latitude: Number(place.latitude_deg),
              longitude: Number(place.longitude_deg),
              layer: check.layer || 'relief',
            },
          });
        }
        for (const conflict of lore.culture_name_conflicts || []) {
          warnings.push({
            title: t('Locked culture names conflict'),
            detail: t('{left} and {right} need distinct author names.', {
              left: conflict.left_name || t('one culture'),
              right: conflict.right_name || t('another culture'),
            }),
          });
        }
        if (audit.high_conflicts || audit.local_high_conflicts) {
          warnings.push({
            title: t('Name review'),
            detail: t('{major} major and {local} local high-conflict names.', {
              major: audit.high_conflicts || 0, local: audit.local_high_conflicts || 0 }),
          });
        }
        if (audit.review_required) {
          warnings.push({
            title: t('Name review'),
            detail: audit.review_required === 1
              ? t('1 generated name matches a famous real or fictional place. Keep or replace each in the Naming Studio.')
              : t('{count} generated names match a famous real or fictional place. Keep or replace each in the Naming Studio.', { count: audit.review_required }),
          });
        }
        // The version open now, said as a day rather than its revision id;
        // the id stays on the eyebrow for whatever needs to wait on it.
        const activeRevision = (manifest.revisions || [])
          .find(revision => revision.id === world.active_revision);
        const savedOn = Formatting?.dateText?.(activeRevision?.created_at,
          { day: 'numeric', month: 'short' }) || '';
        const versionLabel = !world.active_revision ? t('Active world')
          : savedOn ? t('Current version, saved {date}', { date: savedOn }) : t('Current version');
        const dashboard = `
          <span class="eyebrow" data-active-revision="${escapeHtml(world.active_revision || '')}">${escapeHtml(versionLabel)}</span>
          <div class="dashboard-title-row">
            <h2>${escapeHtml(world.name || t('World #{seed}', { seed: world.seed }))}</h2>
            ${state.activeWorldId ? `<button type="button" class="btn btn-ghost btn-sm" data-tip="Choose a new name for this saved world." data-ui-action="rename-world" data-world-id="${escapeHtml(state.activeWorldId)}">${escapeHtml(t('Rename'))}</button>` : ''}
          </div>
          ${thesis ? renderDesignBrief(thesis, regionWorld ? null : world.brief_ledger)
            : `<p>${escapeHtml(t('No description of this world yet. Add a few sentences in Create to guide future variations.'))}</p>`}
          ${!regionWorld && ((world.story_checks || []).length || world.candidate_promise?.review_checks?.length) ? `<ul class="saved-story-checks">${renderPromise(world.candidate_promise)}${(world.story_checks || []).map(check => {
            // The card this world was chosen from, where it answered otherwise.
            const card = (world.candidate_promise?.checks || []).find(row => row.id && row.id === check.id);
            const measured = check.actual || savedCount(check);
            const label = check.label && !String(measured).includes(check.label)
              ? `${escapeHtml(check.label)}: ` : '';
            // Said as a reader would: what the finished world has, what was
            // asked for, and what the preview showed when it differs.
            return `<li class="${check.passed ? 'pass' : 'miss'}"${check.method ? ` data-tip="${escapeHtml(check.method)}"` : ''}><strong>${escapeHtml(check.passed ? t('Kept:') : t('Missed:'))}</strong>
              ${label}${escapeHtml(t('{measured}, where you asked for {target}.', { measured, target: check.target }))}${
              card?.changed || card?.measurement_changed ? ` ${escapeHtml(t('The preview showed {card}.', { card: card.on_card }))}` : ''}</li>`;
          }).join('')}</ul>` : ''}
          ${!regionWorld && (preview.contract?.checks || []).some(check => check.scored === false)
            ? `<ul class="preview-story-checks">${preview.contract.checks
                .filter(check => check.scored === false).map(check =>
                  `<li><strong data-i18n="Left to you:">Left to you:</strong> ${escapeHtml(check.label)}. ${escapeHtml(check.unmeasured || check.target)}</li>`)
                .join('')}</ul>` : ''}
          ${regionRows.length ? `<dl class="dashboard-region-facts" aria-label="${escapeHtml(t('The region'))}">${regionRows
            .map(([term, said]) => `<div><dt>${escapeHtml(t(term))}</dt><dd>${escapeHtml(said)}</dd></div>`).join('')}</dl>`
            : regionWorld ? `<p class="dashboard-region-pending">${escapeHtml(regionWorld.disc
              ? t('Disc world · {size} across', { size: displayUnit('distance-km', regionWorld.disc.diameter_km, 0) })
              : t('Region · {size}', { size: regionWorld.size }))} · ${escapeHtml(t('Its region map is built again from the saved world when you open it.'))}</p>`
            : `<ul class="dashboard-facts">${facts.slice(0, 3).map(item => `<li>${escapeHtml(item)}</li>`).join('')}</ul>`}
          ${renderVersionUpdate(versionUpdate)}
          ${state.activeWorldId && !regionWorld ? '<section id="world-meaning" class="world-meaning" aria-labelledby="world-meaning-title" hidden></section>' : ''}
          ${state.activeWorldId && world.realms_setting?.available && !regionWorld ? '<section id="world-realms" class="dashboard-realms" data-realms-host="row" aria-label="Realms and settlements" data-i18n-attrs="aria-label"></section>' : ''}
          ${renderFindings(warnings)}
          ${renderHealth(simulationHealth, Boolean(state.activeWorldId), warnings, activeRevision, openHealthSections)}
          <div class="dashboard-meta">
            <span>${escapeHtml(t('Seed {seed}', { seed: value(world.seed) }))}</span>
            <span>${escapeHtml(state.activeWorldId ? t('Saved project') : t('Preview only'))}</span>
          </div>
          ${simulationUpgradeAvailable || bestDrawingAvailable || atlasLater ? `<div class="dashboard-atlas-action dashboard-output-action">
            <strong>${escapeHtml(outputHeading)}</strong>
            ${bestDrawingAvailable ? `<span>${leadIn(t('{lead} redraw eligible maps at 4×{size} from this exact saved world. The simulation remains {width} × {height}; no geography or lore is changed.', {
              size: bestDrawingWidth && bestDrawingHeight ? ` (${value(bestDrawingWidth)} × ${value(bestDrawingHeight)})` : '',
              width: value(savedResolution.width), height: value(savedResolution.height) }), t('Best-quality drawings'))}</span>` : ''}
            ${simulationUpgradeAvailable ? `<span>${leadIn(t('{lead} uses the same seed and saved recipe in a separate {width} × {height} project, then rebuilds the complete Map Library. Broad geography should remain familiar, but finer coastlines, rivers, climate boundaries, settlements, names, and generated lore can change. This project stays untouched.', {
              width: value(savedResolution.full_width), height: value(savedResolution.full_height) }), t('Full simulation rebuild'))}</span>` : ''}
            ${atlasLater ? '<span data-i18n="Everything the atlas needs is saved. Making it later does not rebuild terrain, climate, rivers, towns, names or lore.">Everything the atlas needs is saved. Making it later does not rebuild terrain, climate, rivers, towns, names or lore.</span>' : ''}
            ${simulationUpgradeAvailable ? '<label data-i18n="Terrain for the finer project">Terrain for the finer project <select id="resolution-upgrade-terrain-mode"><option value="recipe" data-i18n="Rebuild the saved recipe">Rebuild the saved recipe</option><option value="keep_ground" data-i18n="Keep current ground and coastline">Keep current ground and coastline</option></select></label><span data-i18n="Keep current ground stretches today’s heights and coast onto the finer map without inventing new detail; climate, rivers, ice, towns and lore can still change.">Keep current ground stretches today’s heights and coast onto the finer map without inventing new detail; climate, rivers, ice, towns and lore can still change.</span>' : ''}
            <div class="dashboard-output-actions">
              ${simulationUpgradeAvailable ? '<button type="button" class="btn btn-primary btn-sm" data-ui-action="upgrade-simulation-resolution" data-i18n="Rebuild at full simulation resolution">Rebuild at full simulation resolution</button>' : ''}
              ${bestDrawingAvailable ? `<button type="button" class="btn ${simulationUpgradeAvailable ? 'btn-ghost' : 'btn-primary'} btn-sm" data-ui-action="use-best-quality-maps">${escapeHtml(bestDrawingEnabled ? t('Use automatic map detail') : t('Use best-quality drawings'))}</button>` : ''}
              ${atlasLater ? `<button type="button" class="btn ${simulationUpgradeAvailable || bestDrawingAvailable ? 'btn-ghost' : 'btn-primary'} btn-sm" data-ui-action="create-publication-atlas" data-i18n="Create publication atlas">Create publication atlas</button>` : ''}
            </div>
            ${bestDrawingAvailable ? `<span id="best-map-quality-status" class="dashboard-output-status" role="status" aria-live="polite">${escapeHtml(bestDrawingEnabled
              ? t('Best-quality mode is on. Eligible maps draw at 4× when opened.')
              : t('Higher-detail maps are generated and cached when you open them.'))}</span>` : ''}
          </div>` : ''}
          `;
        const buildHeading = t('How this world was built');
        const buildDisclosure = state.activeWorldId ? `<details class="build-record-panel">
          <summary data-i18n="How this world was built">${escapeHtml(buildHeading)}</summary>
          <div id="world-build-record"></div>
        </details>` : '';
        const checkpoint = state.activeWorldId ? '<button type="button" class="btn btn-ghost btn-sm dashboard-checkpoint" data-tip="Save a named recovery point for this version of the world." data-ui-action="create-checkpoint" data-i18n="Create named checkpoint">Create named checkpoint</button>' : '';
        const revisionHeading = t('Revision history');
        const revisionRows = revisions.map(revision => {
          const health = revision.metadata?.simulation_health;
          const delta = Number(health?.score_delta);
          const deltaLabel = Number.isFinite(delta) && delta !== 0
            ? `${delta > 0 ? '+' : ''}${delta}` : '';
          const isActive = revision.id === world.active_revision;
          return `<button type="button" data-ui-action="restore-revision" data-revision-id="${escapeHtml(revision.id)}" ${isActive ? `disabled data-disabled-reason="${escapeHtml(t('This revision is already active.'))}"` : ''}>
            <strong>${escapeHtml(revisionName(revision) || revision.kind || t('Saved version'))}</strong><span>${escapeHtml(isActive ? t('Current version') : t('Earlier version'))}</span>
            ${health ? `<span class="revision-health health-${escapeHtml(health.status || 'unknown')}">${value(health.score)}/100${deltaLabel ? ` · ${deltaLabel}` : ''}</span>` : ''}
          </button>`;
        }).join('');
        const activePicker = revisionRows ? picker : null;
        const revisionDisclosure = revisionRows ? `<details class="revision-picker">
          <summary data-i18n="Revision history">${escapeHtml(revisionHeading)}</summary>
          <div>${revisionRows}</div>
        </details>` : '';
        if (buildPanel || activePicker) {
          // An overview repaint must keep both lazy disclosures attached.
          // The build response is owned by the host for this world/revision.
          for (const child of [...panel.childNodes]) {
            if (child !== buildPanel && child !== activePicker) child.remove();
          }
          if (buildPanel) {
            buildPanel.insertAdjacentHTML('beforebegin', dashboard);
            buildPanel.insertAdjacentHTML('afterend', checkpoint);
            const heading = buildPanel.querySelector(':scope > summary');
            if (heading.textContent !== buildHeading) heading.textContent = buildHeading;
            if (!activePicker && revisionDisclosure) panel.insertAdjacentHTML('beforeend', revisionDisclosure);
          } else {
            activePicker.insertAdjacentHTML('beforebegin', dashboard + buildDisclosure + checkpoint);
          }
        } else {
          panel.innerHTML = dashboard + buildDisclosure + checkpoint + revisionDisclosure;
        }
        if (activePicker) {
          const heading = activePicker.querySelector(':scope > summary');
          if (heading.textContent !== revisionHeading) heading.textContent = revisionHeading;
          if (shown.revisionRows !== revisionRows) {
            const list = activePicker.querySelector(':scope > div');
            const focused = list.contains(doc.activeElement)
              ? doc.activeElement.dataset.revisionId : null;
            list.innerHTML = revisionRows;
            if (focused) {
              const target = [...list.querySelectorAll('button:not(:disabled)')]
                .find(button => button.dataset.revisionId === focused) || heading;
              target.focus({ preventScroll: true });
            }
          }
        }
        shown.revisionRows = revisionRows;
        /* Realms & settlements fills its own row (realms-control.js), so the
           same control answers here, in the Sculptor and in the Lore editor. */
        context.renderRealms?.();
        realityCheck()?.attach(panel, {
          worldId: state.activeWorldId, revision: world.active_revision || '', request });
        if (drawer && drawer.scrollTop !== scrollTop) drawer.scrollTop = scrollTop;
        loadMeaning(world);
      }

      /* The description the world was made from is what the author asked
         for, not what the map holds. Shown as a world description, its
         declarative sentences ("two continents are large") read as facts
         the map may not have; so it is labelled, and paired with what each
         clause became and what the build measured (world/thesis_ledger.py). */
      function renderDesignBrief(thesis, ledger) {
        const unmet = (ledger?.counts?.missed || 0) + (ledger?.counts?.not_built || 0)
          + (ledger?.counts?.unsupported || 0);
        return `<section class="design-brief" aria-labelledby="design-brief-title">
            <h3 id="design-brief-title" class="design-brief-title" data-i18n="Design brief">Design brief</h3>
            <p class="design-brief-text">${escapeHtml(thesis)}</p>
            <p class="design-brief-note" data-keep-note>${escapeHtml(ledger?.rows?.length
              ? (unmet === 1 ? t('What you asked for when the world was made. 1 goal is not met or not supported; the measured results are below.')
                : unmet ? t('What you asked for when the world was made. {count} goals are not met or not supported; the measured results are below.', { count: unmet })
                  : t('What you asked for when the world was made. The measured results are below.'))
              : t('What you asked for when the world was made, not a description of the map.'))}</p>
            ${Ledger?.markup(ledger, { title: 'What the brief asked for, and what was built',
              fold: 'design-brief-ledger', open: false }) || ''}
          </section>`;
      }

      /* A world built from a chosen candidate: how many of the things its
         preview showed the finished world kept (world/candidate_promise.py).
         The preview's grid and its method note stay out of it: they are the
         engine's business, and the rows below say what moved. */
      function renderPromise(promise) {
        const rows = (promise?.checks || []).filter(row =>
          row.card_passed && row.saved_passed !== null && row.saved_passed !== undefined);
        const reviews = promise?.review_checks || [];
        if (!rows.length && !reviews.length) return '';
        const held = rows.filter(row => row.held).length;
        const inputs = promise.inputs_match ? ''
          : ` ${escapeHtml(t('It was built from different settings than the preview.'))}`;
        const measured = !rows.length ? ''
          : escapeHtml(rows.length === 1
            ? (held ? t('The finished world kept the one thing its preview showed.')
              : t('The finished world did not keep the one thing its preview showed.'))
            : held === rows.length
              ? t('The finished world kept all {total} of the things its preview showed.', { total: rows.length })
              : t('The finished world kept {held} of the {total} things its preview showed.', { held, total: rows.length }));
        const review = reviews.length
          ? ` ${escapeHtml(t('{count} left for you to judge: {labels}.', { count: reviews.length, labels: reviews.map(row => row.label).join(', ') }))}` : '';
        const tone = held !== rows.length ? 'miss' : reviews.length ? 'review' : 'pass';
        return `<li class="${tone}"><strong data-i18n="The preview you picked:">The preview you picked:</strong>
          ${measured}${inputs}${review}</li>`;
      }

      /* Update to this version (world/version_update.py): the offer on a
         world an older build made, what the last update moved while its
         kept copy is in the Library, or whose previous version this is. */
      function renderVersionUpdate(info = {}) {
        const offer = info.offer;
        if (offer) {
          const made = offer.status === 'missing' ? t('Made with an earlier build')
            : t('Made with {version}', { version: offer.made_with });
          const reason = say(offer.i18n?.reason, offer.reason);
          const note = offer.available
            ? t("{version}'s generator may move its continents.", { version: offer.running })
            : reason;
          return `<div class="dashboard-version-update" id="world-version-update">
            <span class="dashboard-version-text"><strong>${escapeHtml(made)}</strong><span>${escapeHtml(note)}</span></span>
            <button type="button" class="btn btn-primary btn-sm" data-tip="Review the update plan before rebuilding this world with the current version." data-ui-action="update-world-version"${offer.available ? '' : ` disabled data-disabled-reason="${escapeHtml(reason)}"`} data-i18n="Update to this version">Update to this version</button>
          </div>`;
        }
        const last = info.last;
        if (last?.kept_present) {
          const report = last.report || {};
          const waiting = Number(report.names?.waiting || 0) + Number(report.entries_waiting || 0)
            + Number(report.capitals_waiting || 0);
          return `<div class="dashboard-version-update is-done" id="world-version-update">
            <span class="dashboard-version-text"><strong>${escapeHtml(t('Updated from {from} to {to}', { from: last.from_label, to: last.to_label }))}</strong><span>${escapeHtml(say(last.i18n?.summary, last.summary || ''))}</span></span>
            <span class="dashboard-version-actions">
              ${waiting ? '<button type="button" class="btn btn-ghost btn-sm" data-ui-action="open-codex-view" data-view="names" data-i18n="Review">Review</button>' : ''}
              <button type="button" class="btn btn-ghost btn-sm" data-ui-action="open-world" data-world-id="${escapeHtml(last.kept?.world_id || '')}" data-i18n="Open previous version">Open previous version</button>
            </span>
          </div>`;
        }
        const kept = info.kept_from;
        if (kept?.world_id) {
          return `<div class="dashboard-version-update is-kept" id="world-version-update">
            <span class="dashboard-version-text"><strong>${escapeHtml(kept.name ? t('Previous version of {name}', { name: kept.name }) : t('Previous version of a world'))}</strong><span>${escapeHtml(kept.updated_to ? t('As it was before the update to {version}.', { version: kept.updated_to }) : t('As it was before the update to a newer version.'))}</span></span>
            <span class="dashboard-version-actions">
              <button type="button" class="btn btn-ghost btn-sm" data-ui-action="open-world" data-world-id="${escapeHtml(kept.world_id)}">${escapeHtml(kept.name ? t('Open {name}', { name: kept.name }) : t('Open it'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-ui-action="put-back-world-version" data-i18n="Use this version">Use this version</button>
            </span>
          </div>`;
        }
        return '';
      }

      /* On a kept copy: use it again in its world's place. The updated
         world goes to Trash; nothing is rebuilt (world/version_update.py). */
      async function putBackVersion() {
        if (!initialized || !state.activeWorldId || state.isGenerating) return;
        const keptId = state.activeWorldId;
        const kept = state.activeWorldData?.version_update?.kept_from;
        if (!kept?.world_id) return;
        const name = kept.name || t('the world');
        if (!await context.requestConfirmation?.({
          eyebrow: 'Previous version',
          title: t('Use this version of {name} again?', { name }),
          description: `${t("It takes {name}'s place and name in the Library, so books, scenes and links point at it again.", { name })}\n`
            + t('The updated {name} goes to Trash, where you can restore it.', { name }),
          confirmLabel: 'Use this version',
        })) return;
        const resumeDrawing = context.pauseMapDrawing?.();
        try {
          let result;
          try {
            result = await trackWork(async () => {
              const response = await request(
                `/api/worlds/${encodeURIComponent(keptId)}/version-update`, {
                  method: 'POST', headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify({ action: 'put-back' }),
                });
              const data = await response.json();
              if (!response.ok) throw new Error(data.error || t('The previous version was not put back'));
              return data;
            }, { control: actionControl('put-back-world-version'), working: 'Putting back…', notice: false });
          } catch (error) {
            context.announce?.('failed', 'The previous version was not put back', error.message, 'Both versions are as they were.');
            return;
          }
          await context.loadArchive?.();
          await context.openWorld?.(result.world_id);
        } finally {
          resumeDrawing?.();
        }
      }

      async function updateVersion() {
        if (!initialized || !state.activeWorldId || state.isGenerating) return;
        const worldId = state.activeWorldId;
        const world = state.activeWorldData || {};
        const name = world.name || worldId;
        const url = `/api/worlds/${encodeURIComponent(worldId)}/version-update`;
        let plan;
        try {
          plan = await trackWork(async () => {
            const response = await request(url, {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ preview: true }),
            });
            const result = await response.json();
            if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('The update could not be planned'));
            return result;
          }, { control: actionControl('update-world-version'), working: 'Checking…', notice: false });
        } catch (error) {
          context.announce?.('failed', 'The update could not be planned', error.message, 'Nothing changed.');
          return;
        }
        if (!initialized || state.activeWorldId !== worldId) return;
        if (!plan.available) {
          context.announce?.('unavailable', 'This world cannot be updated yet', plan.reason || '');
          return;
        }
        if (!await context.requestConfirmation?.({
          eyebrow: t('Update to this version'),
          title: t('Rebuild {name} in {version}?', { name, version: plan.running }),
          ...(context.versionUpdateDialog?.(plan)
            || { description: context.versionUpdateText?.(plan) || '', wide: true }),
          confirmLabel: t('Keep a copy and rebuild'),
        })) return;
        if (state.isGenerating || state.activeWorldId !== worldId) return;
        const version = ++commandVersion;
        state.isGenerating = true;
        prepareGenerationModal(
          t('Keeping a copy as {name}…', { name: plan.keep.name }),
          `${name} · ${t('{from} to {to}', { from: plan.made_with, to: plan.running })}`,
          true,
        );
        try {
          const response = await request(url, {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
          });
          const result = await response.json();
          if (!initialized || version !== commandVersion) return;
          if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('The update did not start'));
          state.activeJobId = worldId;
          context.pollGenerationLogs?.(worldId, {
            kind: 'version_update',
            doneText: t('Updated to {version}. The previous version is in your Library as “{name}”.', { version: plan.running, name: plan.keep.name }),
          });
        } catch (error) {
          if (!initialized || version !== commandVersion) return;
          showGenerationFailure(t('Could not start the update: {reason}. Nothing changed.', { reason: clause(error.message) }));
        }
      }

      function prepareGenerationModal(step, subtitle, cancellable) {
        elements.generationModal?.classList?.remove('hidden');
        if (elements.generationProgressBar) {
          elements.generationProgressBar.style.width = '0%';
          elements.generationProgressBar.classList.add('working');
          elements.generationProgressBar.classList.remove('failed');
        }
        if (elements.generationStepText) elements.generationStepText.textContent = step;
        if (elements.generationSubtitle) elements.generationSubtitle.textContent = subtitle;
        if (elements.generationClock) {
          elements.generationClock.textContent = `0%  ·  ${t('elapsed 0s')}`;
        }
        if (elements.generationLogTerminal) {
          elements.generationLogTerminal.innerHTML = '';
        }
        elements.btnViewGeneratedWorld?.classList?.add('hidden');
        context.setGenerationCancellationAvailable?.(cancellable);
      }

      function showGenerationFailure(message) {
        state.isGenerating = false;
        state.activeJobId = null;
        context.setGenerationCancellationAvailable?.(false);
        elements.generationProgressBar?.classList?.remove('working');
        elements.generationProgressBar?.classList?.add('failed');
        if (elements.generationModal) {
          elements.generationModal.dataset.interactionState = 'failed';
        }
        if (elements.generationStepText) {
          elements.generationStepText.textContent = message;
        }
      }

      async function upgradeResolution() {
        if (!initialized || !state.activeWorldId || state.isGenerating) return;
        const sourceWorldId = state.activeWorldId;
        const world = state.activeWorldData || {};
        const resolution = world.resolution || {};
        const source = `${value(resolution.width)} × ${value(resolution.height)}`;
        const target = `${value(resolution.full_width)} × ${value(resolution.full_height)}`;
        const terrainMode = node('resolution-upgrade-terrain-mode')?.value === 'keep_ground' ? 'keep_ground' : 'recipe';
        const keepGround = terrainMode === 'keep_ground';
        if (!await context.requestConfirmation?.({
          eyebrow: 'Full simulation rebuild',
          title: t('Rebuild {name} at {target}?', { name: world.name || sourceWorldId, target }),
          description: keepGround
            ? t('CartoVox will create a separate {target} project using the current saved ground. Ground elevations are interpolated in metres within each coastline side and the categorical coastline is resampled by nearest neighbour. Existing terrain edits are baked once and kept areas follow the new grid. There is no new subcell terrain evidence. Climate, rivers, ice, biomes, settlements, names, lore and the complete Map Library rebuild and can change. This project remains untouched.', { target })
            : t('CartoVox will create a separate full-resolution project from the same seed and saved recipe, then re-run tectonics, climate, rivers, biomes, settlements, names, lore, and the complete Map Library. Moving from {source} to {target} adds real simulated detail, so broad geography should remain familiar but exact coastlines and downstream canon can change. Names you gave follow each place that is still there; the rest wait in the name review. This project remains untouched.', { source, target }),
          confirmLabel: 'Start full rebuild',
        })) return;

        const version = ++commandVersion;
        state.isGenerating = true;
        prepareGenerationModal(
          t('Copying the saved world recipe…'),
          `${world.name || sourceWorldId} · ${t('{source} to {target} simulation', { source, target })}`,
          true,
        );
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(sourceWorldId)}/upgrade-resolution`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({terrain_mode: terrainMode}),
            });
          const result = await response.json();
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== sourceWorldId) return;
          if (!response.ok) {
            throw new Error(
              result.error || t('Could not start the full-resolution rebuild'));
          }
          state.activeJobId = result.world_id;
          context.pollGenerationLogs?.(result.world_id, {
            doneText: t('Full-resolution simulation ready — the complete Map Library was rebuilt in a separate project.'),
          });
        } catch (error) {
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== sourceWorldId) return;
          showGenerationFailure(
            t('Could not start the full-resolution rebuild: {reason}. This project remains untouched.', { reason: clause(error.message) }));
        }
      }

      async function loadBuildRecord(worldId) {
        const host = node('world-build-record');
        if (!initialized || !host || !worldId) return;
        if (host.dataset.loadedFor === worldId) return;
        const version = ++buildRecordVersion;
        host.dataset.loadedFor = worldId;
        host.innerHTML = '<p class="side-note" data-i18n="Reading the saved configuration…">Reading the saved configuration…</p>';
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/build-record`);
          const data = await response.json();
          if (!initialized || version !== buildRecordVersion
              || state.activeWorldId !== worldId
              || host !== node('world-build-record')) return;
          if (!response.ok) throw new Error(data.error || t('Could not read it'));
          renderedBuildRecord = { host, data };
          host.innerHTML = renderBuildRecord(data);
          if (data.real_earth) loadEarthHeights();
        } catch (error) {
          if (!initialized || version !== buildRecordVersion
              || state.activeWorldId !== worldId
              || host !== node('world-build-record')) return;
          host.innerHTML = `<p class="side-note">${escapeHtml(error.message)}</p>`;
        }
      }

      /* An imported world's terrain in the record: what the main map was,
         whether its elevations are the file's or CartoVox's, and each guide
         layer by name and content hash (studio_routes/library.py). */
      const SOURCE_WORDS = Object.freeze({
        'coastline mask': 'a coastline mask', 'colour map': 'a colour map',
        'contour map': 'a contour map', heightmap: 'a heightmap',
        'coloured relief map': 'a coloured relief map', 'elevations in metres': 'elevations in metres',
        'traced coastline': 'a coastline you traced', map: 'a map',
      });
      function terrainSourceLines(source) {
        const file = source.filename || t('your map');
        const lines = [source.source === 'drawing'
          ? (source.relief === 'supplied'
            ? t('Built on a drawing from the blank canvas; its painted heights were used')
            : t('Built on a drawing from the blank canvas; relief generated by CartoVox'))
          : source.relief === 'supplied'
            ? t('Built on {file}, {kind}; elevations from the file{kept}', { file,
              kind: t(SOURCE_WORDS[source.source] || 'a map'),
              kept: source.kept_as_supplied ? t(', kept as supplied') : '' })
            : t('Built on {file}, {kind}: coastline from the file, relief generated by CartoVox', {
              file, kind: t(SOURCE_WORDS[source.source] || 'a map') })];
        for (const guide of source.guides || []) {
          lines.push(t('Guide layer: {label}, {file}{detail}{hash}', {
            label: t(guide.label || ''), file: guide.filename || '',
            detail: guide.detail ? ` · ${guide.detail}` : '',
            hash: guide.sha256 ? ` · sha256 ${String(guide.sha256).slice(0, 12)}` : '' }));
        }
        return lines;
      }

      /* How many natural features carry Earth's name, and that the peoples,
         nations and cities do not: the one line a Real Earth world opens on. */
      const REAL_NAME_KINDS = Object.freeze([
        ['continents', '{count|one:continent|other:continents}'],
        ['oceans', '{count|one:ocean|other:oceans}'],
        ['waters', '{count|one:sea, gulf or strait|other:seas, gulfs and straits}'],
        ['ranges', '{count|one:mountain range|other:mountain ranges}'],
        ['peaks', '{count|one:peak|other:peaks}'],
        ['rivers', '{count|one:river|other:rivers}'],
        ['lakes', '{count|one:lake|other:lakes}'],
        ['deserts', '{count|one:desert|other:deserts}'],
        ['regions', '{count|one:natural region|other:natural regions}'],
      ]);
      const nameCountKey = forms => '{count} ' + forms;
      /* Real Earth height packs (world/earth_heights.py): optional finer
         heights for close zoom and rings, downloaded only when the author
         clicks. Read when a Real Earth world's record is shown; polled only
         while a download runs. */
      const earthHeights = { packs: null, error: '', timer: null };
      const EARTH_HEIGHT_LINES = {
        '2m': () => t('Every 2 arc-minutes (about 3.7 km): sharper hills when you zoom in.'),
        '1m': () => t('Every arc-minute (about 1.8 km): valleys and ridges at close zoom.'),
        '30s': () => t('Every 30 arc-seconds (about 0.9 km): the finest, for the closest zoom.'),
      };
      const EARTH_HEIGHT_NAMES = {
        '2m': () => t('Standard heights'),
        '1m': () => t('Fine heights'),
        '30s': () => t('Finest heights'),
      };

      function megabytes(bytes) {
        return t('{size} MB', { size: (Number(bytes || 0) / 1048576).toFixed(bytes >= 1048576 * 100 ? 0 : 1) });
      }

      function renderEarthHeights() {
        const intro = `<h4>${escapeHtml(t('Finer heights'))}</h4>
          <p class="side-note">${escapeHtml(t('Optional downloads of finer Earth heights for close zoom and for rings drawn from this globe. Nothing downloads until you choose one.'))}</p>`;
        if (earthHeights.error) return `${intro}<p class="side-note">${escapeHtml(earthHeights.error)}</p>`;
        if (!earthHeights.packs) return `${intro}<p class="side-note">${escapeHtml(t('Reading the height packs…'))}</p>`;
        const rows = earthHeights.packs.map(pack => {
          const packs = sayAll(pack);
          const name = EARTH_HEIGHT_NAMES[pack.quality]?.() || pack.quality;
          const line = EARTH_HEIGHT_LINES[pack.quality]?.() || '';
          const id = escapeHtml(pack.id);
          let state;
          let action;
          if (pack.phase === 'downloading') {
            const share = pack.size ? Math.min(100, Math.round(100 * pack.received / pack.size)) : 0;
            state = `<progress max="100" value="${share}" aria-label="${escapeHtml(t('{name} download', { name }))}"></progress>
              <span>${escapeHtml(t('{percent}% of {size}', { percent: share, size: megabytes(pack.size) }))}</span>`;
            action = `<button type="button" class="btn btn-sm" data-earth-heights-action="cancel" data-earth-heights-pack="${id}">${escapeHtml(t('Cancel'))}</button>`;
          } else if (pack.installed) {
            state = `<span>${escapeHtml(pack.in_use ? t('Installed, in use') : t('Installed'))} · ${escapeHtml(megabytes(pack.size))}</span>`;
            action = `<button type="button" class="btn btn-sm" data-earth-heights-action="remove" data-earth-heights-pack="${id}">${escapeHtml(t('Remove'))}</button>`;
          } else if (!pack.published) {
            state = `<span>${escapeHtml(t('Not available yet'))}</span>`;
            action = '';
          } else {
            state = `<span>${escapeHtml(megabytes(pack.size))}</span>`;
            action = `<button type="button" class="btn btn-sm" data-earth-heights-action="download" data-earth-heights-pack="${id}">${escapeHtml(t('Download'))}</button>`;
          }
          const failed = pack.phase === 'error' && packs.error
            ? `<p class="side-note" role="alert">${escapeHtml(packs.error)}</p>` : '';
          return `<li data-earth-heights-row="${id}"><div class="earth-heights-text"><strong>${escapeHtml(name)}</strong>
            <span class="earth-heights-line">${escapeHtml(line)}</span></div>
            <div class="earth-heights-state">${state}${action}</div>${failed}</li>`;
        }).join('');
        return `${intro}<ul class="earth-heights-list">${rows}</ul>`;
      }

      function showEarthHeights() {
        const holder = node('world-build-record')?.querySelector?.('[data-earth-heights]');
        if (holder) holder.innerHTML = renderEarthHeights();
        clearTimeout(earthHeights.timer);
        earthHeights.timer = null;
        if (initialized && holder && earthHeights.packs?.some(pack => pack.phase === 'downloading')) {
          earthHeights.timer = setTimeout(loadEarthHeights, 700);
        }
      }

      async function loadEarthHeights() {
        try {
          const response = await request('/api/real-earth/heights');
          const data = await response.json();
          if (!response.ok) throw new Error(say(data.i18n?.error, data.error) || t('Could not read it'));
          earthHeights.packs = Array.isArray(data.packs) ? data.packs : [];
          earthHeights.error = '';
        } catch (error) {
          earthHeights.error = error.message;
        }
        showEarthHeights();
      }

      async function actOnEarthHeights(action, pack) {
        if (!action || !pack) return;
        try {
          const response = await request('/api/real-earth/heights', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action, pack }),
          });
          const data = await response.json();
          if (!response.ok) throw new Error(say(data.i18n?.error, data.error) || t('Could not read it'));
          earthHeights.packs = Array.isArray(data.packs) ? data.packs : [];
          earthHeights.error = '';
        } catch (error) {
          earthHeights.error = error.message;
        }
        showEarthHeights();
      }

      // The seasons and warmth the author chose (world/author_seasons.py record).
      function authorSeasons(row) {
        if (!row) return '';
        const lines = [`${say(row.i18n?.label, row.label)}: ${say(row.i18n?.meaning, row.meaning)}`];
        if (Number(row.warmer_c)) {
          lines.push(t('Every temperature is moved by {change}.', {
            change: globalThis.Units.format('temperature-delta-c', Number(row.warmer_c), { sign: true }) }));
        }
        if (row.measured) lines.push(say(row.i18n?.measured, row.measured));
        return `<section data-author-seasons><h3>${escapeHtml(t('Seasons'))}</h3>${
          lines.map(line => `<p>${escapeHtml(line)}</p>`).join('')}</section>`;
      }

      function realEarthNameLine(counts) {
        if (!counts || !Object.keys(counts).length) return '';
        const parts = REAL_NAME_KINDS.filter(([key]) => Number(counts[key]) > 0).map(([key, forms]) =>
          t(nameCountKey(forms), { count: Number(counts[key]) }));
        return parts.length ? `<p>${escapeHtml(t(
          'Real names: {names}. Nations and cities are invented.', { names: parts.join(' · ') }))}</p>` : '';
      }

      function renderBuildRecord(data) {
        if (!data.recorded) {
          return `<p class="side-note">${escapeHtml(data.note
            || t('This world did not save the configuration it was built with.'))}</p>`;
        }
        const resolution = data.resolution || {};
        const grid = resolution.width && resolution.height
          ? `${resolution.width} × ${resolution.height}${resolution.reduced
            && resolution.full_width
            ? ` · ${t('reduced from {width} × {height}', { width: resolution.full_width, height: resolution.full_height })}`
            : ''}`
          : t('not recorded');
        const changed = (data.changed || []).filter(row => row.field !== 'seed');
        const historyDoor = renderHistoryDoor(
          data.geologic_history_id, data.geologic_foundation_age_myr);
        const sources = Object.entries(data.sources || {})
          .filter(([, used]) => used)
          .flatMap(([name]) => (name === 'terrain_import' && data.terrain_source
            ? terrainSourceLines(data.terrain_source)
            : [{
              terrain_import: t('Built on an imported heightfield'),
              tectonic_intent: t('Built with a Tectonic Director intent'),
              geologic_foundation: t('Built on a saved geological history'),
            }[name] || name]));

        return `
          ${data.real_earth ? `<section><h3>${escapeHtml(data.real_earth === 'observed' ? t('Observed Earth') : t('Simulated Earth'))}</h3>
            <p>${escapeHtml(data.real_earth === 'observed' ? t('Terrain, climate, rivers, lakes and land cover come from Earth data. Peoples, settlements and history are generated.') : t('Ground elevations come from NOAA ETOPO 2022 v1 (CC0). Climate is simulated rather than observed. Peoples, nations and settlements are generated.'))}</p>
            <div class="earth-heights" data-earth-heights data-no-hints>${renderEarthHeights()}</div>
            ${data.earth_sources?.length ? `<h4>${escapeHtml(t('Sources'))}</h4><ul>${data.earth_sources.map(line => `<li>${escapeHtml(line)}</li>`).join('')}</ul>` : ''}
            ${data.real_earth === 'named' ? `<p>${escapeHtml(t('Matched physical features use names from Natural Earth (public domain).'))}</p>${realEarthNameLine(data.real_earth_names)}` : ''}</section>` : ''}
          ${authorSeasons(data.author_seasons)}
          <dl class="build-record">
            <dt data-i18n="Seed">Seed</dt><dd>${escapeHtml(String(data.seed ?? t('not recorded')))}</dd>
            <dt data-i18n="Preset">Preset</dt><dd>${escapeHtml(String(data.preset || 'balanced'))}</dd>
            <dt data-i18n="Grid">Grid</dt><dd>${escapeHtml(grid)}</dd>
          </dl>
          ${sources.length ? `<ul class="build-record-sources">${sources.map(source =>
            `<li>${escapeHtml(source)}</li>`).join('')}</ul>` : ''}
          ${historyDoor}
          ${changed.length ? `
            <p class="side-note">${escapeHtml(changed.length === 1
              ? t('1 setting differs from the {preset} preset, out of {total}.', {
                preset: String(data.preset || 'balanced'), total: String(data.field_count) })
              : t('{count} settings differ from the {preset} preset, out of {total}.', { count: changed.length,
                preset: String(data.preset || 'balanced'), total: String(data.field_count) }))}</p>
            <dl class="build-record build-record-changed">${changed.slice(0, 24).map(row => `
              <dt>${escapeHtml(row.field)}</dt>
              <dd>${escapeHtml(String(row.value))}
                <span>${escapeHtml(t('was {value}', { value: String(row.preset) }))}</span></dd>`).join('')}
            </dl>
            ${changed.length > 24 ? `<p class="side-note">${escapeHtml(t('and {count} more.', { count: changed.length - 24 }))}</p>` : ''}`
            : `<p class="side-note">${escapeHtml(t('Nothing was changed from the {preset} preset apart from the seed. All {total} other settings are as that preset left them.', {
               preset: String(data.preset || 'balanced'), total: String(data.field_count) }))}</p>`}
          ${renderBuildTimings(data.build, data.builds)}
          ${data.fit_memory ? `<p class="side-note build-fit">${escapeHtml(
            Formatting.fitMemoryText(data.fit_memory, t))}</p>` : ''}
          ${renderBuildRecordAtlas(data.atlas || {})}
          ${renderLineage(data.lineage)}
          ${renderInterviewRecord(data.interview)}
          <div class="build-record-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Review and edit the saved settings used to build this world." data-ui-action="edit-world-setup"
                    data-i18n="Edit world setup">Edit world setup</button>
            <button type="button" class="btn btn-ghost btn-sm"
                    data-ui-action="reuse-world-recipe" data-i18n="Build another like this">Build another like this</button>
            <button type="button" class="btn btn-ghost btn-sm"
                    data-ui-action="replicate-world"
                    title="Load the seed and every input this world was built from into Create" data-i18n="Replicate this world" data-i18n-attrs="title">Replicate this world</button>
            <button type="button" class="btn btn-ghost btn-sm"
                    data-ui-action="age-world-deep-time"
                    title="Run this world's plates, land and climate 100 to 400 million years forward in Deep Time; this world stays as it is" data-i18n="Age this world" data-i18n-attrs="title">Age this world</button>
            <button type="button" class="btn btn-ghost btn-sm"
                    data-ui-action="export-world-recipe"
                    title="One JSON file with the seed, preset, settings, World Brief, realm roster, tectonic intent and foundation map" data-i18n="Export recipe" data-i18n-attrs="title">Export recipe</button>
          </div>
          <p class="side-note" data-i18n="The recipe is one file another CartoVox can import in Create to rebuild this exact world. It carries inputs only: no maps, lore or file paths.">The recipe is one file another CartoVox can import
            in Create to rebuild this exact world. It carries inputs only: no
            maps, lore or file paths.</p>
          ${renderReseedPanel(data)}`;
      }

      function randomSeed() {
        return Math.floor(Math.random() * 2147483646) + 1;
      }

      /* The way back to the plates. A world promoted from Deep Time keeps
         the id of its history; without this the timeline was one run away
         from being overwritten by the next, and nothing on the World tab
         said the history existed at all. */
      function renderHistoryDoor(historyId, ageMyr) {
        if (!historyId) return '';
        const age = Number(ageMyr);
        return `<p class="build-record-history">
            ${Number.isFinite(age)
              ? `${escapeHtml(t('Built from the era {age} million years into its Deep Time history.', { age: String(Math.round(age)) }))} `
              : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-ui-action="open-geologic-history"
              data-history-id="${escapeHtml(String(historyId))}" data-i18n="Open its Deep Time history">Open its Deep Time history</button>
            <span class="build-record-history-note" data-i18n="Replays the plates that made this world, era by era; the Time strip on the map scrubs the same frames over it.">Replays the plates that made this world, era by era; the Time strip on the map scrubs the same frames over it.</span>
          </p>`;
      }

      function renderLineage(lineage) {
        if (!lineage || lineage.kind !== 'reseed') return '';
        const scope = {
          world: t('a new world seed'),
          story: t('a new story seed on the same land'),
          terrain: t('a new world seed with the same story seed'),
        }[lineage.scope] || t('a new seed');
        const source = `<strong>${escapeHtml(String(lineage.source_world_name || lineage.source_world_id || t('a saved world')))}</strong>`;
        return `<p class="side-note build-record-lineage">${escapeHtml(t('Reseeded from {source} (seed {seed}) with {scope}.', {
          seed: String(lineage.source_seed), scope })).replace('{source}', () => source)}</p>`;
      }

      function renderInterviewRecord(interview) {
        const lines = Array.isArray(interview?.lines) ? interview.lines : [];
        if (!lines.length) return '';
        return `<div class="build-record-interview">
            <span class="eyebrow" data-i18n="What the map could not say">What the map could not say</span>
            <ul>${lines.map(line => `<li>${escapeHtml(String(line))}</li>`).join('')}</ul>
          </div>`;
      }

      /* Reseed: the same inputs, another seed, a new world beside this one.
         For an imported or drawn world the confirmed foundation travels
         straight from the world folder, so the coastline is not confirmed
         again. Three scopes say which seed moves. */
      function renderReseedPanel(data) {
        if (state.activeWorldData?.ring_system) {
          return `<p class="side-note" data-i18n="Reseeding is not available on multi-ring or planet-and-ring worlds yet.">Reseeding is not available on multi-ring or planet-and-ring worlds yet.</p>`;
        }
        const imported = Boolean(data.sources?.terrain_import);
        const storySeed = Number.isInteger(data.story_seed) && data.story_seed >= 0
          ? data.story_seed : data.seed;
        const scopes = [
          ['world', t('Everything the seed decides'),
            imported
              ? t('New relief inside your coastline, new land beyond your map if CartoVox completed it, new climate detail, rivers, hearths, names and lore. Your coastline, painted cover and drawn features stay.')
              : t('New continents, climate, rivers, hearths, names and lore built the same way.')],
          ['story', t('The story only'),
            t('Rebuilds from the saved physical seed and settings, with a new seed for places of power, names, realms and lore. Model updates can change the physical result. Worlds with sculpt or feature edits cannot be reseeded.')],
          ['terrain', t('The land only'),
            imported
              ? t('New relief and generated land under the same story seed, so names and lore stay as close as the new land allows.')
              : t('New continents under the same story seed, so names and lore stay as close as the new land allows.')],
        ];
        return `<details class="reseed-panel" data-reseed-panel>
            <summary data-i18n="Reseed this world">Reseed this world</summary>
            <p class="side-note">${escapeHtml(imported
              ? t('Builds a new world beside this one from the same inputs, with the foundation map exactly as you confirmed it.')
              : t('Builds a new world beside this one from the same inputs.'))}
              ${escapeHtml(storySeed !== data.seed
                ? t('The current world seed is {seed}, its story seed {storySeed}.', { seed: String(data.seed), storySeed: String(storySeed) })
                : t('The current world seed is {seed}.', { seed: String(data.seed) }))}</p>
            <div class="reseed-scopes" role="radiogroup" aria-label="What the new seed changes" data-i18n-attrs="aria-label">
              ${scopes.map(([id, label, detail], index) => `<label class="reseed-scope ${index === 0 ? 'is-selected' : ''}">
                <input type="radio" name="reseed-scope" value="${id}" data-reseed-scope ${index === 0 ? 'checked' : ''}>
                <span><strong>${escapeHtml(label)}</strong><em>${escapeHtml(detail)}</em></span></label>`).join('')}
            </div>
            <div class="reseed-seed-row">
              <label class="composer-field"><span data-i18n="New seed">New seed</span>
                <input type="number" min="0" max="2147483647" step="1" data-reseed-seed
                       value="${randomSeed()}" aria-label="New seed" data-i18n-attrs="aria-label"></label>
              <button type="button" class="btn btn-ghost btn-sm" data-reseed-random data-i18n="Roll again">Roll again</button>
              <button type="button" class="btn btn-primary btn-sm" data-ui-action="reseed-world" data-i18n="Build reseeded world">Build reseeded world</button>
            </div>
            <p class="side-note" data-i18n="This world is untouched. The new one records where it came from.">This world is untouched. The new one records where it came from.</p>
          </details>`;
      }

      async function reseedWorld() {
        if (!initialized || !state.activeWorldId || state.isGenerating) return null;
        const worldId = state.activeWorldId;
        const host = node('world-build-record');
        const panel = host?.querySelector?.('[data-reseed-panel]');
        const scopeInput = panel?.querySelector?.('[data-reseed-scope]:checked');
        const scope = scopeInput?.value || 'world';
        const seedRaw = panel?.querySelector?.('[data-reseed-seed]')?.value;
        const seed = Number.isInteger(Number(seedRaw)) && String(seedRaw).trim() !== ''
          ? Number(seedRaw) : null;
        const name = state.activeWorldData?.name || worldId;
        const body = { scope, seed };
        let plan;
        try {
          // The plan is asked for before the confirmation can appear; the
          // button says so until the dialog does.
          const { response, result } = await trackWork(async () => {
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/reseed`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ...body, preview: true }),
              });
            return { response: answer, result: await answer.json() };
          }, {
            control: panel?.querySelector?.('[data-ui-action="reseed-world"]'),
            working: 'Preparing…', notice: false,
          });
          if (state.activeWorldId !== worldId) return null;
          if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('This world cannot be reseeded.'));
          plan = result.plan;
        } catch (error) {
          if (state.activeWorldId !== worldId) return null;
          context.setRecipeStatus?.(error.message);
          context.announce?.('failed', 'Reseed not started', error.message,
            'The world is unchanged.');
          return null;
        }
        const confirmed = await context.requestConfirmation?.({
          eyebrow: 'Reseed this world',
          title: scope === 'story'
            ? t('Build {name} again with story seed {seed}?', { name, seed: plan.story_seed })
            : t('Build {name} again with seed {seed}?', { name, seed: plan.seed }),
          description: plan.summary,
          confirmLabel: 'Build reseeded world',
        });
        if (!confirmed || state.activeWorldId !== worldId) return null;
        const version = ++commandVersion;
        state.isGenerating = true;
        prepareGenerationModal(
          t('Preparing the reseeded world…'),
          `${name} · ${scope === 'story' ? t('story seed {seed}', { seed: plan.story_seed }) : t('seed {seed}', { seed: plan.seed })} · ${t('{scope} scope', { scope })}`,
          true,
        );
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/reseed`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ scope: plan.scope, seed: scope === 'story' ? plan.story_seed : plan.seed }),
            });
          const result = await response.json();
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== worldId) return null;
          if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('reseed failed'));
          state.activeJobId = result.world_id || null;
          context.pollGenerationLogs?.(result.world_id, {
            doneText: t('Reseeded world ready beside {name}.', { name }),
          });
          return result;
        } catch (error) {
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== worldId) return null;
          showGenerationFailure(
            t('Could not reseed {name}: {reason}. The world is unchanged.', { name, reason: clause(error.message) }));
          return null;
        }
      }

      function formatSeconds(seconds) {
        const total = Math.max(0, Math.round(Number(seconds) || 0));
        if (total < 60) return `${total}s`;
        const minutes = Math.floor(total / 60);
        const rest = total % 60;
        if (minutes < 60) return rest ? `${minutes}m ${rest}s` : `${minutes}m`;
        return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
      }

      /* Where the build's time went, measured rather than estimated. The
         phases are the pipeline's own; the bars are shares of the total. */
      /* One recorded build (world.json's ``builds``): what made it, at which
         tier, how long it took and the day it finished. */
      function buildFacts(row, { day = true } = {}) {
        const tier = Helpers.BUILD_TIERS[row.tier];
        let finished = '';
        try {
          finished = day && row.finished_at
            ? new Date(Number(row.finished_at) * 1000).toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.(), { dateStyle: 'medium' }) : '';
        } catch (_error) { finished = ''; }
        // Said as the Library's card says it (web/formatting.js).
        const took = globalThis.AtlasFormatting?.duration?.(Number(row.seconds)) ?? formatSeconds(row.seconds);
        // One phrase, as the Library says it: "Rebuilt locally in 3m 10s".
        return [t(Helpers.BUILT_IN[row.kind] || 'Built in {time}', { time: took }), tier ? t(tier) : '', finished]
          .filter(Boolean).join(' · ');
      }

      /* The world's own record of its builds, newest first, with a short
         history below the last one. A world from before the record began
         has none, and the summary's phase timings stand alone. */
      function renderBuildHistory(builds) {
        const rows = (Array.isArray(builds) ? builds : [])
          .filter(row => Helpers.BUILD_KINDS[row?.kind] && Number(row.seconds) > 0);
        if (!rows.length) return '';
        const [last, ...earlier] = rows;
        return `
          <p class="build-last"><strong>${escapeHtml(t('Last build: {facts}', { facts: buildFacts(last) }))}</strong></p>
          ${earlier.length ? `<p class="build-history-heading">${escapeHtml(t('Earlier builds'))}</p>
            <ol class="build-history-list">${earlier.slice(0, 5).map(row =>
              `<li>${escapeHtml(buildFacts(row))}</li>`).join('')}</ol>` : ''}`;
      }

      function renderBuildTimings(build, builds) {
        const history = renderBuildHistory(builds);
        if (!build || !Number.isFinite(Number(build.total_seconds))) {
          return history ? `<div class="build-timings">${history}</div>`
            : '<p class="side-note" data-i18n="Build time was not recorded for this world; worlds built from now on record every phase.">Build time was not recorded for this world; worlds built from now on record every phase.</p>';
        }
        const total = Math.max(1, Number(build.total_seconds));
        const phases = (build.phases || [])
          .filter(row => Number(row.seconds) > 0)
          .sort((left, right) => Number(right.seconds) - Number(left.seconds));
        const grid = build.grid && build.grid.width
          ? { width: value(build.grid.width), height: value(build.grid.height) } : null;
        const builtIn = `<strong>${escapeHtml(t('Built in {time}', { time: formatSeconds(total) }))}</strong>`;
        const builtLine = escapeHtml(grid
          ? t('{built} at {width} × {height} on this machine.', grid)
          : t('{built} on this machine.')).replace('{built}', () => builtIn);
        return `
          <div class="build-timings">
            ${history || `<p>${builtLine}</p>`}
            ${phases.length ? `<ol class="build-timing-list">${phases.slice(0, 8).map(row => {
              const share = Math.min(100, Math.round(100 * Number(row.seconds) / total));
              return `<li>
                <span class="build-timing-label">${escapeHtml(String(row.label || row.key))}</span>
                <span class="build-timing-bar"><i style="width:${share}%"></i></span>
                <span class="build-timing-value">${escapeHtml(formatSeconds(row.seconds))} · ${share}%</span>
              </li>`;
            }).join('')}</ol>` : ''}
          </div>`;
      }

      function renderBuildRecordAtlas(atlas) {
        if (atlas.plate_count) {
          return `<p class="side-note">${escapeHtml(atlas.plate_count === 1
            ? t('Illustrated atlas: 1 plate already drawn.')
            : t('Illustrated atlas: {count} plates already drawn.', { count: atlas.plate_count }))}</p>`;
        }
        if (atlas.source_available) {
          return `<p class="side-note">${escapeHtml(t('No illustrated plates yet. They can still be drawn from the saved fields — see {action} above, or the Atlas tab.'))
            .replace('{action}', () => `<strong>${escapeHtml(t('Create publication atlas'))}</strong>`)}</p>`;
        }
        return `<p class="side-note" data-i18n="No illustrated plates, and this world did not save the atlas source needed to add them later. Re-simulating it once with the illustrated atlas enabled creates them.">No illustrated plates, and this world did not
          save the atlas source needed to add them later. Re-simulating it once
          with the illustrated atlas enabled creates them.</p>`;
      }

      async function reuseRecipe() {
        if (!initialized) return;
        const host = node('world-build-record');
        const worldId = host?.dataset.loadedFor;
        if (!worldId) return;
        let data;
        try {
          // The record is read before the confirmation can appear; the
          // button says so until the dialog does.
          const response = await trackWork(() => request(
            `/api/worlds/${encodeURIComponent(worldId)}/build-record`), {
            control: actionControl('reuse-world-recipe'), working: 'Reading…', notice: false,
          });
          data = await response.json();
          if (state.activeWorldId !== worldId) return;
          if (!response.ok || !data.recorded) {
            throw new Error(
              data.note || t('This world did not save what it was built with.'));
          }
        } catch (error) {
          if (state.activeWorldId !== worldId) return;
          context.setRecipeStatus?.(error.message);
          context.announce?.(
            'failed', 'Saved recipe could not be opened', error.message,
            'The source world and your current Create settings are unchanged.');
          return;
        }
        const overrides = {};
        (data.changed || []).forEach(row => {
          if (row.field !== 'seed') overrides[row.field] = row.value;
        });
        const count = Object.keys(overrides).length;
        const name = state.activeWorldData?.name || worldId;
        if (!await context.requestConfirmation?.({
          eyebrow: 'Build another like this',
          title: t("Use {name}'s settings in Create?", { name }),
          description: count === 1
            ? t('Its {preset} preset and the 1 setting it changed are loaded onto the Create sheet. The seed is not copied, so you get a different world built the same way. Nothing generates until you ask.', { preset: data.preset })
            : count
              ? t('Its {preset} preset and the {count} settings it changed are loaded onto the Create sheet. The seed is not copied, so you get a different world built the same way. Nothing generates until you ask.', { preset: data.preset, count })
              : t('It used the {preset} preset unchanged. That preset is selected in Create; the seed is not copied.', { preset: data.preset }),
          confirmLabel: 'Load into Create',
        })) return;
        if (state.activeWorldId !== worldId) return;

        const recipes = context.readRecipes?.() || [];
        const record = {
          schemaVersion: context.recipeSchema?.(),
          id: context.newRecipeId?.(recipes),
          name: context.cleanRecipeName?.(`Like ${name}`),
          preset: data.preset || 'balanced',
          overrides,
        };
        context.switchTab?.('explorer');
        if (count && (context.authoredRecipes?.() || []).length
            < Number(context.maxRecipes?.())) {
          context.writeRecipes?.(recipes.concat([record]));
          context.renderPresetOptions?.();
          await context.applyRecipe?.(record.id);
          context.setRecipeStatus?.(t('Loaded {name}\'s settings and saved them as "{recipe}".', { name, recipe: record.name }));
        } else {
          // syncPresetUI owns this control's value; the list holds the
          // current shape and your recipes, not all nine shapes.
          context.syncPresetUI?.(record.preset);
          await context.loadSettingsSchema?.({ reset: true, values: overrides });
          context.syncRecipeControls?.();
          context.setRecipeStatus?.(count
            ? t("Loaded {name}'s settings. Your recipe list is full, so they were not saved as a recipe.", { name })
            : t('Selected the {preset} preset, which is what {name} used.', { preset: record.preset, name }));
        }
      }

      function renderFinding(finding) {
        const category = finding.category || 'project_warning';
        const severity = finding.severity || 'warning';
        const kindLabel = category === 'question_to_inspect'
          || severity === 'question'
          ? t('Question to inspect')
          : category === 'health_failure' ? t('Health failure')
            : category === 'plausibility_warning' ? t('Plausibility warning')
              : t('Project warning');
        const affectedShare = Number(finding.affectedShare);
        // In the reader's decimal mark (web/formatting.js).
        const percent = String(Number((affectedShare * 100).toFixed(2)));
        const affected = Number.isFinite(affectedShare) && affectedShare > 0
          ? t('{share} of land', { share: value(Formatting?.localDecimal?.(percent) ?? percent, '%') }) : '';
        const confidence = finding.confidence
          && finding.confidence !== 'unknown'
          ? ({ low: t('low confidence'), medium: t('medium confidence'), high: t('high confidence') })[finding.confidence]
            || t('{level} confidence', { level: finding.confidence }) : '';
        const metadata = [affected, confidence].filter(Boolean).join(' · ');
        const place = finding.location;
        /* A plausibility finding with a saved place frames and outlines it,
           as a health finding does; one without is shown at its worst cell. */
        const locationAction = finding.plausibilityId && finding.place?.cells?.length
          ? `<button type="button" class="health-action" data-tip="Centre the map on this place." data-ui-action="plausibility-focus" data-check-id="${escapeHtml(finding.plausibilityId)}">${escapeHtml(t('Show on map'))}</button>`
          : place && Number.isFinite(place.latitude)
          && Number.isFinite(place.longitude)
          ? `<button type="button" class="health-action" data-tip="Centre the map on this place." data-ui-action="health-focus" data-latitude="${place.latitude}" data-longitude="${place.longitude}" data-layer="${escapeHtml(place.layer || 'relief')}" data-i18n="Show me where">Show me where</button>`
          : '';
        const explainAction = finding.explain && finding.plausibilityId
          ? `<button type="button" class="health-action" data-tip="Inspect the measurements behind this finding at its map cell." data-ui-action="plausibility-explain" data-check-id="${escapeHtml(finding.plausibilityId)}">${escapeHtml(t('Explain this cell'))}</button>`
          : '';
        const namedAction = finding.action?.id
          ? `<button type="button" class="health-action" data-ui-action="${escapeHtml(finding.action.id)}">${escapeHtml(finding.action.label || t('Resolve'))}</button>`
          : '';
        const ground = finding.ground
          ? `<small class="health-check-ground">${escapeHtml(say(finding.ground.i18n?.message, finding.ground.message || ''))}</small>` : '';
        const placeActions = [locationAction, explainAction].filter(Boolean).join('');
        return `<div class="project-finding">
          <span class="project-finding-kind finding-${escapeHtml(category)}">${escapeHtml(kindLabel)}</span>
          <strong>${escapeHtml(finding.title || t('Worth a look'))}</strong>
          <p>${escapeHtml(finding.detail || '')}</p>
          ${metadata ? `<span class="project-finding-meta">${escapeHtml(metadata)}</span>` : ''}
          ${ground}
          ${finding.caveat ? `<p class="project-finding-caveat"><strong data-i18n="Why this may be legitimate">Why this may be legitimate</strong>${escapeHtml(finding.caveat)}</p>` : ''}
          ${finding.recommendedAction ? `<p class="project-finding-action"><strong data-i18n="Next check">Next check</strong>${escapeHtml(finding.recommendedAction)}</p>` : ''}
          ${placeActions ? `<span class="project-finding-actions">${placeActions}</span>` : namedAction}
        </div>`;
      }

      function renderFindings(findings) {
        if (!findings.length) {
          return '<div class="world-health good"><span data-i18n="Project files current">Project files current</span></div>';
        }
        const [first, ...rest] = findings;
        const questions = findings.filter(finding =>
          finding.category === 'question_to_inspect'
            || finding.severity === 'question').length;
        const warnings = findings.length - questions;
        const heading = questions === findings.length
          ? t('Questions to inspect') : t('Project findings');
        const findingSummary = [
          questions ? (questions === 1 ? t('1 question') : t('{count} questions', { count: questions })) : '',
          warnings ? (warnings === 1 ? t('1 warning') : t('{count} warnings', { count: warnings })) : '',
        ].filter(Boolean).join(' · ');
        return `<div class="project-findings">
          <div class="project-findings-head">
            <span class="health-kicker">${escapeHtml(heading)}</span>
            <span>${escapeHtml(t('{count} total', { count: findings.length }))} · ${escapeHtml(findingSummary)}</span>
          </div>
          ${renderFinding(first)}
          ${rest.length ? `<details class="project-findings-more">
            <summary>${escapeHtml(t('{count} more', { count: rest.length }))}</summary>
            ${rest.map(renderFinding).join('')}
          </details>` : ''}
        </div>`;
      }

      /* A finding used to be a title and a sentence, and a score of 94 with
         no way to learn what the six points were for. The report already
         carries the expectation, the cost, the suggested action and the
         caveat for every check; this puts them where the finding is read.
         Nothing here is invented: an empty field is left out, not filled. */
      function renderCheckExplanation(check) {
        if (!['error', 'warning'].includes(check.status)) return '';
        const rows = [];
        if (check.expectation) rows.push([t('What it checks'), checkText(check, 'expectation')]);
        const cost = Number(check.score_effect);
        const system = check.system ? systemName(check.system) : '';
        if (Number.isFinite(cost) && cost !== 0) {
          const points = Math.abs(cost) === 1 ? t('1 point off the score while it stands.')
            : t('{count} points off the score while it stands.', {count: Math.abs(cost)});
          rows.push([t('What it costs'), system ? `${system}. ${points}` : points]);
        } else if (system) {
          rows.push([t('Where it sits'), system]);
        }
        const fix = check.suggested_action ? checkText(check, 'suggested_action') : checkText(check, 'recommended_action');
        if (fix) rows.push([t('How to fix it'), fix]);
        if (check.caveat) rows.push([t('Why this may be legitimate'), checkText(check, 'caveat')]);
        const evidence = Object.entries(check.evidence || {})
          .filter(([, item]) => ['number', 'string', 'boolean'].includes(typeof item))
          .map(([key, item]) => `${key.replace(/_/g, ' ')}: ${typeof item === 'number' ? value(Number(item.toFixed ? Number(item.toFixed(3)) : item)) : String(item)}`);
        if (evidence.length) rows.push([t('Measured'), evidence.join(' · ')]);
        if (!rows.length) return '';
        return `<details class="health-check-why">
            <summary>${t('What this means and how to fix it')}</summary>
            <dl>${rows.map(([label, text]) =>
              `<dt>${escapeHtml(label)}</dt><dd>${escapeHtml(String(text))}</dd>`).join('')}</dl>
          </details>`;
      }

      function renderHealth(report, canLoad, reviewFindings = [], activeRevision = null, openSections = new Set()) {
        if (!report) {
          return canLoad
            ? `<div class="simulation-health is-loading"><span class="health-kicker">${t('Simulation health')}</span><p>${t('Checking the saved world…')}</p></div>`
            : '';
        }
        const counts = report.counts || {};
        const checks = Array.isArray(report.checks) ? report.checks : [];
        /* A finding in ground the author supplied is about their drawing,
           which CartoVox keeps, so it reads after the findings about
           generated ground (world/health_places.py). On an imported world
           every finding says whose ground it is; only the author's ranks last. */
        const authored = check => ['imported', 'drawn', 'preserved'].includes(check.ground?.source);
        const findings = checks.filter(check =>
          ['error', 'warning'].includes(check.status))
          .map((check, index) => ({ check, index, authored: authored(check) }))
          .sort((a, b) => (a.authored - b.authored) || (a.index - b.index))
          .map(row => row.check);
        /* An Earth-like world set beside the real Earth: information, kept
           apart from the model's limits so it reads as a comparison. */
        const earthRows = checks.filter(check => check.system === 'Compared with Earth');
        /* The draft tier the author chose (world/health.py): a note of its
           own at the head, neither a finding nor a model limit. */
        const tierNote = checks.find(check => check.status === 'info'
          && check.evidence?.draft_tier === 'sketch') || null;
        const informational = checks.filter(check =>
          ['info', 'not_applicable'].includes(check.status)
            && check.system !== 'Compared with Earth' && check !== tierNote);
        const passed = checks.filter(check => check.status === 'pass');
        const comparison = report.comparison || null;
        const independentQuestions = reviewFindings.filter(finding =>
          finding.category === 'question_to_inspect'
            || finding.severity === 'question').length;
        const statusLabel = report.status === 'attention' ? t('Needs attention')
          : report.status === 'review' ? t('Review suggested')
            : independentQuestions ? t('No flagged issues · questions remain') : t('No flagged issues');

        /* Where a finding is (world/health_places.py): a place to frame and
           outline, or the whole world. A finding saved before places were
           recorded knows only its cell, and is shown there. */
        const placeNote = check => {
          const place = check.place;
          if (place?.kind === 'world') {
            return `<small class="health-check-place">${escapeHtml(t('This is about the whole world, so there is no one place to show.'))}</small>`;
          }
          if (Array.isArray(place?.plates) && place.plates.length === 2) {
            return `<small class="health-check-place">${escapeHtml(t('Between plate {first} and plate {second}.', {
              first: value(Number(place.plates[0]) + 1), second: value(Number(place.plates[1]) + 1) }))}</small>`;
          }
          return '';
        };
        /* What came of a repair at the rebuild (world/health.py
           compare_health_reports), with the two numbers when it eased the
           finding without clearing it. */
        const repairOutcome = item => {
          const words = { resolved: t('cleared'), improved: t('now a warning'),
            persistent: t('still standing'), new: t('appeared'), worsened: t('worse'),
            unchanged: t('unchanged'), reduced: t('reduced') };
          const said = words[item.outcome] || words.unchanged;
          if (item.outcome !== 'reduced') return said;
          const shown = number => (String(item.measure || '').endsWith('_share')
            ? `${value(Number((number * 100).toFixed(2)))}%` : value(number));
          return `${said} (${shown(item.before)} → ${shown(item.after)})`;
        };
        const repairLabel = repair => (repair.kind === 'guided_sculpt'
          ? t('Prepare repair') : t('Preview repair'));
        const basinCandidates = check => check.id === 'hydrology.closed_basins'
          ? (check.evidence?.outlet_candidates || check.repair?.drained || []) : [];
        const basinCard = (check, preview) => {
          const data = preview.data?.preview;
          const grid = check.place?.grid || [];
          const pitLabel = row => {
            let lat = Number(row.latitude), lon = Number(row.longitude);
            if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
              const width = Number(grid[0]), height = Number(grid[1]);
              if (!(width > 0 && height > 0)) return value(row.cell);
              lat = Number((90 - (Math.floor(row.cell / width) + .5) * 180 / height).toFixed(2));
              lon = Number(((row.cell % width + .5) * 360 / width - 180).toFixed(2));
            }
            const shaped = globalThis.AtlasMapGeometry?.shapedPointText?.({ lat, lon });
            if (shaped) return shaped;
            return `${value(lat)}°, ${value(lon)}°`;
          };
          const status = preview.loading ? t('Measuring what it reaches on the saved world…') : preview.error || '';
          return `<div class="health-repair-preview health-basin-preview" data-health-repair-card="${escapeHtml(check.id)}" role="group" aria-label="${escapeHtml(t('Basin outlet repair'))}">
            <label>${escapeHtml(t('Choose a basin'))}
              <select>${basinCandidates(check).map(row => `<option value="${Number(row.cell)}"${Number(row.cell) === preview.pit ? ' selected' : ''}>${escapeHtml(t('{place} · {depth} m deep', { place: pitLabel(row), depth: value(row.depth_m) }))}</option>`).join('')}</select>
            </label>
            ${status ? `<p role="status">${escapeHtml(status)}</p>` : ''}
            ${data ? `<p>${escapeHtml(t('Outlet cut · {count} cells · up to {depth} m deep', { count: value(data.cuts.length), depth: value(Math.round(data.depth_m)) }))}</p>
            <p>${escapeHtml(t('Downstream · {count} land cells beyond the basin · {area} of contributing ground', { count: value(data.downstream_cells), area: displayUnit('area-km2', data.catchment_km2, 0) }))}</p>
            <p>${escapeHtml(t('Downstream shows where water can drain on the saved ground. It does not estimate flood depth.'))}</p>
            <div class="map-basin-key">
              <span class="map-basin-key-basin">${escapeHtml(t('Basin'))}</span>
              <span class="map-basin-key-cut">${escapeHtml(t('Outlet cut'))}</span>
              <span class="map-basin-key-downstream">${escapeHtml(t('Downstream reach'))}</span>
            </div>` : ''}
            <span class="health-check-actions">
              <button type="button" class="health-action" data-ui-action="basin-repair-preview" ${preview.loading ? 'disabled' : ''}>${escapeHtml(t('Preview outlet'))}</button>
              ${data ? `<button type="button" class="health-action" data-ui-action="health-repair-show">${escapeHtml(t('Show on map'))}</button>
              <button type="button" class="health-action health-action-repair" data-ui-action="health-repair-apply" data-check-id="${escapeHtml(check.id)}">${escapeHtml(t('Apply outlet cut'))}</button>` : ''}
              <button type="button" class="health-action" data-ui-action="health-repair-discard">${escapeHtml(t('Discard'))}</button>
            </span>
          </div>`;
        };
        /* A setting repair being previewed: what it reaches, measured on the
           saved world, and the choice (web/app-world.js previewSettingRepair). */
        const repairCard = check => {
          const preview = state.healthRepairPreview;
          if (!preview || preview.checkId !== check.id || preview.worldId !== state.activeWorldId) return '';
          if (preview.basin) return basinCard(check, preview);
          const repair = check.repair || {};
          const title = say(repair.i18n?.title, repair.title || '');
          const guidance = say(repair.i18n?.guidance, repair.guidance || '');
          const reach = preview.data?.preview
            ? say(preview.data.preview.i18n?.message, preview.data.preview.message || '') : '';
          const status = preview.loading ? t('Measuring what it reaches on the saved world…')
            : preview.error || '';
          const estimate = preview.data?.estimate;
          const time = say(estimate?.i18n?.range_text, estimate?.range_text || '');
          const applyLabel = time ? t('Apply and rebuild · about {time}', { time }) : t('Apply and rebuild');
          const local = basinCandidates(check).length
            ? t('For a single basin, use {action} to change its outlet.', { action: t('Repair a basin outlet') })
            : '';
          return `<div class="health-repair-preview" data-health-repair-card="${escapeHtml(check.id)}" role="group" aria-label="${escapeHtml(t('Repair preview'))}">
            <strong>${escapeHtml(title)}</strong>
            ${guidance ? `<p>${escapeHtml(guidance)}</p>` : ''}
            ${reach ? `<p>${escapeHtml(reach)}</p>` : ''}
            ${status ? `<p class="health-repair-status" role="status">${escapeHtml(status)}</p>` : ''}
            <p>${escapeHtml(t('This setting applies across the whole world and requires a full rebuild.'))}</p>
            ${local ? `<p>${escapeHtml(local)}</p>` : ''}
            <p class="health-repair-note">${escapeHtml(t('Your current world is kept in its history as a restore point when you apply.'))}</p>
            ${preview.data && !time ? `<p>${escapeHtml(t('Estimate unavailable'))}</p>` : ''}
            ${time && estimate?.basis === 'reference' ? `<p>${escapeHtml(t('Time is estimated on a reference computer.'))}</p>` : ''}
            <span class="health-check-actions">
              <button type="button" class="health-action health-action-repair" data-ui-action="health-repair-apply" data-check-id="${escapeHtml(check.id)}" ${preview.data ? '' : 'disabled'}>${escapeHtml(applyLabel)}</button>
              ${preview.data?.preview?.place || check.place?.cells?.length ? `<button type="button" class="health-action" data-ui-action="health-repair-show" data-check-id="${escapeHtml(check.id)}">${escapeHtml(t('Show on map'))}</button>` : ''}
              <button type="button" class="health-action" data-ui-action="health-repair-discard" data-check-id="${escapeHtml(check.id)}">${escapeHtml(t('Discard'))}</button>
            </span>
          </div>`;
        };
        const checkButton = check => {
          const location = check.location || null;
          const place = Array.isArray(check.place?.cells) && check.place.cells.length ? check.place : null;
          const centre = place?.center || location;
          const actions = [];
          if (centre) {
            actions.push(`<button type="button" class="health-action" data-tip="Centre the map on this place." data-ui-action="health-focus" data-check-id="${escapeHtml(check.id)}" data-latitude="${Number(centre.latitude)}" data-longitude="${Number(centre.longitude)}" data-layer="${escapeHtml(location?.layer || 'relief')}">${t('Show on map')}</button>`);
          }
          if (check.status === 'warning'
              && ((check.id === 'terrain.compact_inland_seas' && check.repair?.kind === 'prepared_sculpt')
                || (check.id === 'ecology.biome_speckle' && check.repair?.kind === 'generation_setting'))) {
            actions.push(`<button type="button" class="health-action" data-ui-action="health-repair-compare" data-check-id="${escapeHtml(check.id)}">${escapeHtml(t('Build repair comparison'))}</button>`);
          }
          if (location && check.repair) {
            actions.push(`<button type="button" class="health-action health-action-repair" data-ui-action="health-repair" data-check-id="${escapeHtml(check.id)}">${repairLabel(check.repair)}</button>`);
          }
          if (basinCandidates(check).length) {
            actions.push(`<button type="button" class="health-action health-action-repair" data-ui-action="basin-repair-open" data-check-id="${escapeHtml(check.id)}">${escapeHtml(t('Repair a basin outlet'))}</button>`);
          }
          const preview = repairCard(check);
          const basinOpen = state.healthRepairPreview?.basin && state.healthRepairPreview.checkId === check.id;
          const ground = check.ground
            ? `<small class="health-check-ground">${escapeHtml(say(check.ground.i18n?.message, check.ground.message || ''))}</small>` : '';
          return `<div class="health-check health-${escapeHtml(check.status)}${authored(check) ? ' is-authored' : ''}">
            <span class="health-check-icon">${check.status === 'error' ? '!' : check.status === 'warning' ? '△' : check.status === 'pass' ? '✓' : 'i'}</span>
            <span><strong>${escapeHtml(checkText(check, 'title') || check.id)}</strong><small>${escapeHtml(checkText(check, 'message') || '')}</small>${ground}${placeNote(check)}${renderCheckExplanation(check)}${basinOpen ? '' : preview}</span>
            ${actions.length ? `<span class="health-check-actions">${actions.join('')}</span>` : ''}
            ${basinOpen ? preview : ''}
          </div>`;
        };

        const appliedBasin = activeRevision?.kind === 'basin_repair'
          && activeRevision.metadata?.basin_repair_before ? activeRevision : null;
        return `<details class="simulation-health health-${escapeHtml(report.status || 'healthy')}" ${findings.length || openSections.size ? 'open' : ''}>
          <summary>
            <span><span class="health-kicker">${t('Simulation health')}</span><strong>${escapeHtml(statusLabel)}</strong></span>
            <span class="health-score" aria-label="${escapeHtml(t('Check score: {score} out of 100', {score: value(report.score)}))}">${value(report.score)}<small>/100 · ${t('check score')}</small></span>
          </summary>
          <p>${escapeHtml(say(report.i18n?.summary, report.summary || ''))}</p>
          <p class="health-score-scope">${t('The score summarises the available checks for this save. Physical accuracy requires independent calibration.')}</p>
          ${appliedBasin ? `<button type="button" class="health-action" data-ui-action="basin-repair-undo" data-revision="${escapeHtml(appliedBasin.id)}">${escapeHtml(t('Undo basin repair'))}</button>` : ''}
          <div class="health-counts">
            <span>${escapeHtml(t('{count} errors', {count: value(counts.errors || 0)}))}</span>
            <span>${escapeHtml(t('{count} warnings', {count: value(counts.warnings || 0)}))}</span>
            <span>${escapeHtml(t('{count} passed', {count: value(counts.passed || 0)}))}</span>
          </div>
          ${tierNote ? `<div class="health-tier-note" role="note">
            <strong>${escapeHtml(checkText(tierNote, 'title'))}</strong>
            <small>${escapeHtml(checkText(tierNote, 'message'))}</small>
            <small>${escapeHtml(checkText(tierNote, 'suggested_action'))}</small>
          </div>` : ''}
          ${comparison ? `<div class="health-comparison">
            <div class="health-comparison-heading">
              <span>${t('Since previous revision')}</span>
              <strong class="${Number(comparison.score_delta) > 0 ? 'is-positive' : Number(comparison.score_delta) < 0 ? 'is-negative' : ''}">${escapeHtml(t('{change} points', {change: `${Number(comparison.score_delta) > 0 ? '+' : ''}${value(comparison.score_delta || 0)}`}))}</strong>
            </div>
            <div class="health-comparison-counts">
              <span><strong>${value(comparison.resolved?.length || 0)}</strong> ${t('resolved')}</span>
              <span><strong>${value(comparison.persistent?.length || 0)}</strong> ${t('persistent')}</span>
              <span><strong>${value(comparison.introduced?.length || 0)}</strong> ${t('new')}</span>
            </div>
            ${comparison.resolved?.length ? `<small class="health-comparison-detail is-positive">${escapeHtml(t('Resolved: {checks}', {checks: comparison.resolved.map(item => checkText(item, 'title') || item.id).join(', ')}))}</small>` : ''}
            ${comparison.introduced?.length ? `<small class="health-comparison-detail is-negative">${escapeHtml(t('New: {checks}', {checks: comparison.introduced.map(item => checkText(item, 'title') || item.id).join(', ')}))}</small>` : ''}
            ${comparison.attempted_repairs?.length ? `<div class="health-repair-outcomes">${comparison.attempted_repairs.map(item => `<span class="is-${escapeHtml(item.outcome || 'unchanged')}"><strong>${escapeHtml(checkText(item, 'title') || item.check_id)}</strong> ${escapeHtml(repairOutcome(item))}</span>`).join('')}</div>` : ''}
          </div>` : ''}
          ${findings.length ? `<div class="health-checks">${findings.map(checkButton).join('')}</div>`
            : `<p class="health-clear">${t('No blocking or review-level anomalies detected.')}${independentQuestions
              ? ` ${independentQuestions === 1 ? t('1 independent plausibility question remains; it does not affect this score.')
                : escapeHtml(t('{count} independent plausibility questions remain; they do not affect this score.', {count: independentQuestions}))}`
              : ''}</p>`}
          ${earthRows.length ? `<details class="health-more" data-health-section="earth" ${openSections.has('earth') ? 'open' : ''}><summary>${escapeHtml(t('Compared with Earth ({count})', {count: earthRows.length}))}</summary><div>${earthRows.map(checkButton).join('')}</div></details>` : ''}
          ${realityCheck()?.fold(openSections.has('reality')) || ''}
          ${informational.length ? `<details class="health-more" data-health-section="limits" ${openSections.has('limits') ? 'open' : ''}><summary>${escapeHtml(t('Model limits & unavailable checks ({count})', {count: informational.length}))}</summary><div>${informational.map(checkButton).join('')}</div></details>` : ''}
          ${passed.length ? `<details class="health-more" data-health-section="passed" ${openSections.has('passed') ? 'open' : ''}><summary>${escapeHtml(t('Passed checks ({count})', {count: passed.length}))}</summary><div>${passed.map(checkButton).join('')}</div></details>` : ''}
        </details>`;
      }

      async function loadHealth(world) {
        if (!initialized || !world?.id) return;
        const worldId = world.id;
        const version = ++healthVersion;
        Promise.all([
          context.loadClimatePlausibility?.(worldId),
          context.loadNationBriefReport?.(worldId),
        ]).then(() => {
          if (initialized && version === healthVersion
              && state.activeWorldId === worldId) render(world);
        }).catch(error => logWarn('World review findings unavailable:', error));
        const embedded = world.simulation_health;
        if (Number(embedded?.schema_version || 0)
            >= Number(context.healthSchemaVersion?.())) return;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/health`);
          const report = await response.json();
          if (!initialized || version !== healthVersion
              || state.activeWorldId !== worldId) return;
          if (!response.ok) {
            throw new Error(report.error || t('health assessment failed'));
          }
          world.simulation_health = report;
          state.activeWorldData = world;
          render(world);
        } catch (error) {
          if (!initialized || version !== healthVersion
              || state.activeWorldId !== worldId) return;
          logWarn('Simulation health unavailable:', error);
          world.simulation_health = {
            status: 'attention',
            score: 0,
            summary: `Health assessment unavailable: ${error.message}`,
            counts: { errors: 1, warnings: 0, passed: 0 },
            checks: [],
          };
          render(world);
        }
      }

      async function createCheckpoint() {
        if (!initialized || !state.activeWorldId || state.isGenerating) return;
        const worldId = state.activeWorldId;
        const label = await context.requestTextInput?.({
          title: 'Create named checkpoint',
          description: 'Give this recoverable revision a short, memorable label.',
          initial: 'Before the next major lore pass',
          confirmLabel: 'Create checkpoint',
        });
        if (!label || state.activeWorldId !== worldId) return;
        const version = ++commandVersion;
        try {
          const { response, result } = await trackWork(async () => {
            const ringId = state.activeWorldData?.ring_system?.active_ring_id || '';
            const payload = ringId ? { label, ring: ringId } : { label };
            const answer = await request(
              `/api/worlds/${encodeURIComponent(worldId)}/checkpoint`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload),
              });
            return { response: answer, result: await answer.json() };
          }, {
            control: actionControl('create-checkpoint'), working: 'Creating…',
            notice: { title: 'Still creating the checkpoint', detail: 'The world’s canon is being copied into a recoverable revision.' },
          });
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== worldId) return;
          if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('checkpoint failed'));
          state.activeWorldData = result.world;
          context.updateActiveWorldBadge?.(result.world);
          render(result.world);
          await context.loadArchive?.();
        } catch (error) {
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== worldId) return;
          context.announce?.(
            'failed', 'Checkpoint was not created', error.message,
            'The active revision is unchanged. Try again after checking the Studio connection.');
        }
      }

      async function restoreRevision(revisionId) {
        if (!initialized || !state.activeWorldId || state.isGenerating) return;
        const worldId = state.activeWorldId;
        // The version by the name its row showed, so the question says which.
        const chosen = (state.activeWorldData?.manifest?.revisions || [])
          .find(revision => revision.id === revisionId);
        const chosenName = revisionName(chosen) || chosen?.kind || '';
        if (!await context.requestConfirmation?.({
          title: 'Restore this saved version?',
          description: chosenName
            ? t('“{name}” becomes the world again. The current version is kept as a checkpoint first, then every map and the lore are rebuilt from it.', { name: chosenName })
            : t('The current canon is checkpointed first, then all dependent maps and lore are rebuilt from that revision.'),
          confirmLabel: 'Restore revision',
        })) return;
        if (state.activeWorldId !== worldId) return;
        const version = ++commandVersion;
        state.isGenerating = true;
        prepareGenerationModal(
          t('Preparing to restore saved version…'),
          `${worldId} · ${t('non-destructive revision restore')}`,
          false,
        );
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/revisions/${encodeURIComponent(revisionId)}/restore`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: '{}',
            });
          const result = await response.json();
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== worldId) return;
          if (!response.ok) throw new Error(say(result.i18n?.error, result.error) || t('restore failed'));
          // A restore rebuilds the whole world, so it gets a build's reveal,
          // opening on the world as it stands until the restored one forms.
          context.pollGenerationLogs?.(worldId, {
            kind: 'restore', reveal: true,
            doneText: t('Saved version restored and rebuilt.'),
          });
        } catch (error) {
          if (!initialized || version !== commandVersion
              || state.activeWorldId !== worldId) return;
          showGenerationFailure(
            t('Could not restore that saved version: {reason}. The active revision remains unchanged.', { reason: clause(error.message) }));
        }
      }

      const controller = Object.freeze({
        init,
        dispose,
        renderStats,
        locateExtreme,
        render,
        upgradeResolution,
        updateVersion,
        putBackVersion,
        renderVersionUpdate,
        loadBuildRecord,
        renderBuildRecord,
        renderBuildRecordAtlas,
        reuseRecipe,
        renderFinding,
        renderFindings,
        renderHealth,
        loadHealth,
        createCheckpoint,
        restoreRevision,
        reseedWorld,
        renderReseedPanel,
        renderLineage,
        renderInterviewRecord,
        loadMeaning,
        meaningFinding,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
