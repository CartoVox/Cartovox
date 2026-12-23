/* CartoVox Create › A region: a county, a kingdom or a continent as the
   world's home map (docs/region-worlds.md, R2; world/region_worlds.py).

   1. Describe. The size (a preset from 50 × 50 miles to a continent, or the
      author's own width and height in miles or km), the detail (Standard,
      High or Ultra, each with this machine's estimate from
      POST /api/region-world/plan, refused when it will not fit), and what it
      is like: one menu each for its climate, wetness, terrain, coast, water,
      polity, latitude band and planet, every one Any to begin with
      (world/region_worlds.py REGION_CHOICES), and the author's own words,
      optional, folded beneath them. Read back as the window search reads
      them, and remembered for the next visit.
   2. Choose a place. POST /api/region-world/host builds the host planet (a
      Sketch world, Quick for a large region) from the same choices and
      words, followed on this sheet; then POST …/region-world/candidates
      shows the places on it that fit, each a preview cut from the planet.
   3. Build. POST …/region-world frames the chosen place as a region map and
      builds it at the chosen detail through the region map job; the world
      then opens on the region (continent-maps.js openHome).

   The sheet replaces Create's seed search while the route is a region
   (region-worlds.css). Loads with the Create workspace, not at Library
   start.

   A disc world (docs/design/disc-worlds.md, world/disc_worlds.py) is the
   same sheet while the route is a disc (data-region-shape="disc"): its
   size, where the sun goes, its span and its Edge instead of a region's
   size, coast and latitude; its globe is built, the one disc on it is
   shown (with Another disc for a new globe), and it is built as the
   world's home map. Its own words choose its settings. */
(function attachAtlasRegionCreate(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRegionCreate = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regionCreateModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const units = () => Units;
  const KM_PER_MI = 1.609344;

  /* Grouped as the sizes beside it are: "3,000 × 3,000 km · Scale bar
     1,500 km", not one figure each way. */
  function distanceText(km, digits = 0) {
    const imperial = units()?.current() === 'imperial';
    return `${localeNumber(imperial ? km / KM_PER_MI : km, { maximumFractionDigits: digits })} ${imperial ? 'mi' : 'km'}`;
  }

  function dimensionsText(widthKm, heightKm) {
    const imperial = units()?.current() === 'imperial';
    const factor = imperial ? KM_PER_MI : 1;
    return t(imperial ? '{width} × {height} mi' : '{width} × {height} km', {
      width: grouped(widthKm / factor), height: grouped(heightKm / factor),
    });
  }

  const LEVEL_NAMES = Object.freeze({ standard: 'Standard', high: 'High', ultra: 'Ultra (16K)' });
  const TIER_NAMES = Object.freeze({ sketch: 'Sketch', quick: 'Quick' });
  const POLL_MS = 1000;
  const PLAN_DELAY_MS = 260;
  // What the sheet remembers between visits, as the rest of Create does.
  const STORE_KEY = 'cartovox.regionChoices.v1';

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return localeNumber(Number(value || 0), {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  function bytesText(bytes) {
    const value = Number(bytes) || 0;
    if (value >= 1024 ** 3) return `${grouped(value / 1024 ** 3, 1)} GB`;
    return `${grouped(Math.max(1, value / 1024 ** 2))} MB`;
  }

  function timeText(seconds) {
    const value = Math.max(1, Math.round(Number(seconds) || 0));
    if (value < 90) return t('about {count} s', { count: value });
    if (value < 5400) return t('about {count} min', { count: Math.round(value / 60) });
    return t('about {count} h', { count: grouped(value / 3600, 1) });
  }

  function cellText(metres) {
    const value = Number(metres) || 0;
    if (units()?.current() === 'imperial') {
      const size = value >= KM_PER_MI * 1000
        ? distanceText(value / 1000, 1) : units().format('length-m', value, { digits: 0 });
      return t('{size} cells', { size });
    }
    return value >= 1000 ? t('{size} km cells', { size: grouped(value / 1000, value >= 10000 ? 0 : 1) })
      : t('{size} m cells', { size: grouped(value, value < 10 ? 1 : 0) });
  }

  function latLonText(lat, lon) {
    return `${grouped(Math.abs(lat), 1)}° ${lat >= 0 ? 'N' : 'S'}, ${grouped(Math.abs(lon), 1)}° ${lon >= 0 ? 'E' : 'W'}`;
  }

  /* Built slower than its cores allow, this much at least, a level's card
     says why: this machine's memory runs fewer tiles at once. */
  const SLOW_SHARE = 1.25;

  /* The longest fact a level's card keeps on one line. A longer one, German's
     "298 MB auf dem Datenträger", breaks between its words: held whole it was
     wider than the card's column and broke inside "Datenträ / ger". */
  const WHOLE_FACT = 16;

  function factText(fact) {
    return fact.length <= WHOLE_FACT ? fact.replace(/ /g, ' ')
      : fact.replace(/(\d) (?=\S)/g, '$1 ');
  }

  /* What a level's card says, from the plan: its memory is the whole build
     with as many tiles at once as this machine's memory allows. */
  function levelModel(level) {
    const estimate = level?.estimate || {};
    const refused = estimate.fits === false;
    // Each fact holds together and the line breaks only between them: the
    // card's narrow column read "10 MB on / disk".
    let text = refused ? (estimate.refusal?.message || t('Too large for this machine'))
      : t('{time} · {disk} on disk · {memory} memory', {
        time: timeText(level?.total_seconds), disk: bytesText(estimate.disk_bytes),
        memory: bytesText(estimate.peak_bytes) })
        .split(' · ').map(factText).join(' · ');
    const seconds = Number(estimate.seconds) || 0;
    const fast = Number(estimate.seconds_unlimited) || seconds;
    if (!refused && estimate.memory_limited && seconds >= SLOW_SHARE * fast) {
      const others = (Number(level?.total_seconds) || seconds) - seconds;
      text += `. ${t('Builds {count} tiles at a time to fit this machine\'s memory, so expect {time} rather than {fast}', {
        count: grouped(estimate.limited_workers), time: timeText(others + seconds),
        fast: timeText(others + fast) })}`;
    }
    return {
      cell: `${cellText(level?.cell_m)} · ${grouped(level?.width)} × ${grouped(level?.height)}`,
      estimate: text,
      refused,
    };
  }

  /* What an ask says: a chosen option by its menu and name ("Climate:
     Cold"), a word by what it was read as. */
  function askLabel(ask) {
    return ask.group ? `${t(ask.group)}: ${t(ask.says)}` : t(ask.says);
  }

  /* Two choices that contradict each other, said as the sheet's note:
     which wins and why ("Water: Fjords needs a coast, so Coast: Inland is
     read as Coastal"); the loser may be the author's own words. */
  function conflictText(row) {
    const side = value => (value?.group ? askLabel(value) : '');
    return t(row.note, { winner: side(row.winner), loser: side(row.loser),
      asks: row.loser?.asks ? t(row.loser.asks) : '' });
  }

  /* What a disc's card says: its land, its hub's and its rim's climate,
     its highest ground. */
  function discModel(row) {
    const degrees = value => Units.format('temperature-c', value);
    return {
      facts: [
        t('{share}% land', { share: Math.round((Number(row.land_share) || 0) * 100) }),
        t('{hub} at the hub, {rim} at the rim', { hub: degrees(row.hub_temperature_c), rim: degrees(row.rim_temperature_c) }),
        t('{rain} of rain', { rain: Units.format('precipitation-mm', row.precipitation_mm) }),
        t('up to {height} m', { height: grouped(row.highest_m) }),
      ].join(' · '),
    };
  }

  /* What a candidate's card says. Its fit is said as the asks it meets,
     not a percentage: most places that meet every ask score the same, and
     nine cards all saying "100% match" told the author nothing. */
  function candidateModel(row, asks) {
    const facts = [
      latLonText(row.lat, row.lon),
      t('{share}% land', { share: Math.round((Number(row.land_share) || 0) * 100) }),
      t('{temperature} a year', {
        temperature: Units.format('temperature-c', row.temperature_c) }),
      t('{rain} of rain', {
        rain: Units.format('precipitation-mm', row.precipitation_mm) }),
      t('up to {height}', {
        height: units()?.format('length-m', row.highest_m) ?? `${grouped(row.highest_m)} m` }),
    ];
    const meets = (asks || []).filter(ask => ask.kind in (row.meets || {}))
      .map(ask => ({ label: askLabel(ask), met: Boolean(row.meets[ask.kind]) }));
    const met = meets.filter(item => item.met).length;
    const fit = !meets.length ? '' : met === meets.length ? t('Meets all you asked')
      : t('Meets {met} of {count}', { met, count: meets.length });
    return { facts: facts.join(' · '), meets, fit };
  }

  /* Surprise me: a value for every menu still on Any, and again for the
     menus the last roll set. A menu the author set is theirs and is kept,
     which is the lock: set a menu and the next roll leaves it alone. Each
     menu is { name, value, options } with its options' values; "any" is
     never rolled. */
  function rollChoices(menus, rolled = [], random = Math.random) {
    const again = new Set(rolled);
    const values = {};
    const names = [];
    for (const menu of menus || []) {
      if (menu.value !== 'any' && !again.has(menu.name)) continue;
      const options = (menu.options || []).filter(value => value && value !== 'any');
      if (!options.length) continue;
      values[menu.name] = options[Math.min(options.length - 1, Math.floor(random() * options.length))];
      names.push(menu.name);
    }
    return { values, rolled: names };
  }

  /* The planet a sheet searched, kept between visits: a disc's globe, or a
     region's host planet, by shape, with the step and card on screen. The
     server keeps an unchosen planet this long (region_worlds.py
     ABANDONED_HOST_SECONDS), so an older one is not looked for. */
  const HOST_KEPT_MS = 6 * 3600 * 1000;
  const KEPT_STEPS = Object.freeze(['candidates', 'build']);

  /* The kept planet for `shape`, or null when none is kept or it is too old. */
  function keptSheet(sheets, shape, now = Date.now()) {
    const row = sheets && typeof sheets === 'object' ? sheets[shape] : null;
    if (!row || typeof row !== 'object' || typeof row.worldId !== 'string' || !row.worldId
        || typeof row.key !== 'string') return null;
    const at = Number(row.at);
    if (!(at > 0) || now - at > HOST_KEPT_MS) return null;
    return {
      worldId: row.worldId, key: row.key, at,
      ...(Number.isInteger(row.seed) ? { seed: row.seed } : {}),
      step: KEPT_STEPS.includes(row.step) ? row.step : 'candidates',
      chosen: Number.isInteger(row.chosen) && row.chosen >= 0 ? row.chosen : null,
    };
  }

  /* `sheets` with `shape`'s planet kept as `row`, or forgotten when `row` is
     null (built into a world, cancelled, or replaced). */
  function keepSheet(sheets, shape, row) {
    const out = { ...(sheets && typeof sheets === 'object' && !Array.isArray(sheets) ? sheets : {}) };
    if (!row?.worldId) delete out[shape];
    else {
      out[shape] = {
        worldId: String(row.worldId), key: String(row.key || ''), at: Number(row.at) || Date.now(),
        ...(Number.isInteger(row.seed) ? { seed: row.seed } : {}),
        step: KEPT_STEPS.includes(row.step) ? row.step : 'candidates',
        chosen: Number.isInteger(row.chosen) ? row.chosen : null,
      };
    }
    return out;
  }

  function create(doc, win, {rememberDraft = true} = {}) {
    const el = id => doc.getElementById(id);
    const bridge = () => win.AtlasEditorBridge || {};
    const section = () => el('create-region');
    const tab = () => el('tab-explorer');
    let initialized = false;
    let planTimer = 0;
    let planVersion = 0;
    let plan = null;
    const inferredChoices = new Set();
    const explicitChoices = new Set();
    // The host planet built for this sheet, and the inputs it was built from.
    let host = null;
    let candidates = null;
    let chosen = null;
    let chosenIndex = null;
    // The planet each shape last searched, kept between visits (keptSheet).
    let sheets = {};
    let busy = false;
    let pollTimer = 0;
    // The host planet being built now (its current id), so Cancel can stop it.
    let building = null;
    /* The host planet's star and orbit: Create's own Star & orbit panel
       (celestial-settings.js) on settings of this sheet's own, whose
       baseline is the chosen planet's values. Loaded when its fold first
       opens; until then, and while nothing in it is moved, the planet is
       built exactly as without it. */
    const orbit = { settingsSchema: [], settingsValues: {}, settingsBaseline: {} };
    let orbitPanel = null;
    let orbitPlanet;
    let orbitVersion = 0;
    // Remembered changes, put back once the panel has loaded.
    let orbitPending = {};
    // The year follows Kepler's law until the author types one, as Create's
    // "Keep the year in step" does.
    let yearLinked = true;
    // The menus the last Surprise me set: rolled again by the next one,
    // and the author's as soon as they move one themselves.
    let rolled = [];

    /* A region, or a disc world (the route says which). */
    function shape() {
      return section()?.dataset.regionShape === 'disc' ? 'disc' : 'region';
    }

    /* A disc's own settings (world/disc_worlds.py clean_disc). */
    function discBody() {
      const picked = name => section()?.querySelector(`input[name="${name}"]:checked`)?.value;
      return {
        size: picked('disc-size') || '3000km', sun: picked('disc-sun') || 'rim',
        span: el('disc-span')?.value || 'wide', edge: el('disc-edge')?.value || 'falls',
        warm: el('disc-warm')?.value || 'rim', band: el('disc-band')?.value || 'usual',
        cold: el('disc-cold')?.value || 'none',
        // The author's land share, only when one is set: blank leaves the
        // planet and the words to decide, as before. One out of range is
        // shown by its field (find), never read.
        ...(el('disc-land')?.value && el('disc-land').checkValidity()
          ? { target_land_fraction: Number(el('disc-land').value) } : {}),
        // A ring placed or a band sized at a distance of the author's own.
        ...Object.fromEntries(['warm', 'band', 'cold']
          .filter(name => el(`disc-${name}`)?.value === 'custom')
          .map(name => [`${name}_km`, Number(el(`disc-${name}-km`)?.value) || 0])),
        // A two-sided disc (world/disc_faces.py): its light, a coin-flip's
        // climate and whether its faces' peoples know each other.
        ...(el('disc-face-count')?.value === 'two' ? {
          faces: 'two', light: el('disc-light')?.value || 'flip',
          lean: el('disc-lean')?.value || 'temperate', unaware: Boolean(el('disc-unaware')?.checked),
        } : {}),
      };
    }

    /* A sun standing over the hub always warms the hub: where the warmest
       ring or a cold ring falls is a choice only under a sun circling over
       the rim, and a cold ring takes the warmest ring's place. A distance
       of the author's own shows only when its menu asks for one. */
    function syncDiscSun() {
      const body = discBody();
      const two = body.faces === 'two';
      const hubSun = body.sun === 'hub';
      const hide = (id, hidden) => { if (el(id)) el(id).hidden = hidden; };
      // A two-sided disc's light is its own: the sun's place and the rings
      // are a one-faced disc's.
      hide('disc-light-field', !two);
      hide('disc-lean-field', !two || body.light !== 'flip');
      hide('disc-unaware-field', !two);
      const suns = section()?.querySelector('.disc-suns');
      if (suns) suns.hidden = two;
      hide('disc-cold-field', two || hubSun);
      hide('disc-warm-field', two || hubSun || body.cold !== 'none');
      hide('disc-warm-km-field', two || hubSun || body.cold !== 'none' || body.warm !== 'custom');
      hide('disc-cold-km-field', two || hubSun || body.cold !== 'custom');
      hide('disc-band-field', two);
      hide('disc-band-km-field', two || body.band !== 'custom');
    }

    /* The seed the disc's globe is built from, or null for a new one. */
    function discSeed() {
      const field = el('disc-seed');
      if (shape() !== 'disc' || !field || field.value === '') return null;
      return Number(field.value);
    }

    /* The disc's diameter, as the sheet says it. */
    function discSize() {
      const diameter = Number(plan?.disc?.diameter_km) || Number(String(discBody().size).replace('km', '')) || 0;
      return grouped(diameter);
    }

    function sizeBody() {
      const picked = section()?.querySelector('input[name="region-size"]:checked')?.value || '50mi';
      if (picked !== 'custom') return { size: picked };
      return {
        width: Number(el('region-width')?.value),
        height: Number(el('region-height')?.value),
        unit: el('region-unit')?.value || 'mi',
      };
    }

    function level() {
      return section()?.querySelector('input[name="region-level"]:checked')?.value || 'standard';
    }

    /* The menus' choices, without the ones on Any; a disc's without the
       region's own (its coast and water). */
    function choices() {
      const out = {};
      const disc = shape() === 'disc';
      for (const select of section()?.querySelectorAll('[data-region-choice]') || []) {
        if (disc && select.closest('.region-only')) continue;
        if (inferredChoices.has(select.dataset.regionChoice)) continue;
        if (select.value && select.value !== 'any') out[select.dataset.regionChoice] = select.value;
      }
      return out;
    }

    function inputs() {
      const own = orbitChanges();
      if (shape() === 'disc') {
        return {
          shape: 'disc', disc: discBody(), level: level(), choices: choices(),
          brief: String(el('region-brief')?.value || '').trim(),
          ...(Object.keys(own).length ? { orbit: own } : {}),
        };
      }
      // A region of a flat world: its host is a sheet, with no latitude.
      const flat = el('region-host-shape')?.value === 'flat';
      return {
        ...sizeBody(),
        level: level(),
        choices: choices(),
        brief: String(el('region-brief')?.value || '').trim(),
        latitude_band: flat ? 'auto' : el('region-latitude')?.value || 'auto',
        ...(flat ? { shape: 'flat' } : {}),
        ...(Object.keys(own).length ? { orbit: own } : {}),
      };
    }

    // -- Star and orbit ------------------------------------------------------

    function orbitNames() {
      return (win.AtlasCelestialSettings?.GROUPS || []).find(group => group.id === 'star')
        ?.fields.map(field => field.name) || [];
    }

    /* The settings the author moved from the planet's own: what the host
       planet is built with on top of its planet (world/region_worlds.py
       clean_orbit). */
    function orbitChanges() {
      if (!orbit.settingsSchema.length) return { ...orbitPending };
      const out = {};
      for (const name of orbitNames()) {
        const value = orbit.settingsValues[name];
        if (value !== undefined && String(value) !== String(orbit.settingsBaseline[name])) out[name] = value;
      }
      return out;
    }

    function keepYearInStep(name) {
      if (name === 'year_length_days') {
        yearLinked = false;
        return;
      }
      if (!yearLinked || !['orbital_distance_au', 'star_mass_solar', 'day_length_hours'].includes(name)) return;
      const days = win.AtlasCelestialSettings?.keplerLocalDays(orbit.settingsValues);
      if (days === null || days === undefined) return;
      const field = orbit.settingsSchema.flatMap(group => group.fields || [])
        .find(row => row.name === 'year_length_days') || {};
      let next = days;
      if (Number.isFinite(field.min)) next = Math.max(field.min, next);
      if (Number.isFinite(field.max)) next = Math.min(field.max, next);
      orbit.settingsValues.year_length_days = next;
    }

    /* The chosen planet's settings as the panel's baseline (the values the
       host planet starts from), the author's moved values kept over them;
       loaded again when the planet changes. */
    async function loadOrbit() {
      const planet = el('region-planet')?.value;
      const profile = planet && planet !== 'earthlike' ? planet : null;
      if (orbit.settingsSchema.length && orbitPlanet === profile) return;
      const version = ++orbitVersion;
      const moved = orbitChanges();
      const { ok, body } = await postJson('/api/config', { preset: 'balanced', planet_profile: profile })
        .catch(() => ({ ok: false, body: {} }));
      if (!ok || version !== orbitVersion) return;
      orbit.settingsSchema = body.groups || [];
      orbit.settingsBaseline = {};
      orbit.settingsValues = {};
      for (const group of orbit.settingsSchema) {
        for (const field of group.fields || []) {
          orbit.settingsBaseline[field.name] = field.value;
          orbit.settingsValues[field.name] = field.value;
        }
      }
      for (const [name, value] of Object.entries(moved)) {
        if (name in orbit.settingsBaseline) orbit.settingsValues[name] = value;
      }
      orbitPending = {};
      orbitPlanet = profile;
      if (!orbitPanel && win.AtlasCelestialSettings) {
        orbitPanel = win.AtlasCelestialSettings.create({
          document: doc, state: orbit, escapeHtml,
          fetch: (...args) => win.fetch(...args),
          setTimeout: (callback, delay) => win.setTimeout(callback, delay),
          clearTimeout: timer => win.clearTimeout(timer),
          ids: { controls: 'region-celestial-controls', consequences: 'region-celestial-consequences',
            chip: 'region-celestial-chip', lighting: null, actions: null },
          groups: ['star', 'axis'],
          noteSettingChange: () => remember(),
          keepYearInStep,
        });
        orbitPanel.init();
      } else {
        orbitPanel?.render();
      }
    }

    /* A flat world's sheet has no latitude: the band waits while one is chosen. */
    function syncHostShape() {
      const latitude = el('region-latitude');
      if (latitude) latitude.disabled = el('region-host-shape')?.value === 'flat';
    }

    function storage() {
      try { return win.localStorage || null; } catch (_error) { return null; }
    }

    function remember() {
      if (!rememberDraft) return;
      const picked = section()?.querySelector('input[name="region-size"]:checked')?.value || '50mi';
      const kept = {
        size: picked, level: level(), choices: choices(),
        latitude_band: el('region-latitude')?.value || 'auto',
        host_shape: el('region-host-shape')?.value || 'globe',
        brief: String(el('region-brief')?.value || ''),
        width: el('region-width')?.value, height: el('region-height')?.value,
        unit: el('region-unit')?.value, orbit: orbitChanges(), disc: discBody(),
        rolled, sheets: keepShown(),
      };
      const store = storage();
      try { store?.setItem(STORE_KEY, JSON.stringify(kept)); } catch (_error) { /* not kept */ }
    }

    /* The kept planets, with this shape's as it is on screen now. */
    function keepShown() {
      const step = section()?.dataset.regionStep;
      sheets = keepSheet(sheets, shape(), host && !busy ? {
        ...host, step, chosen: step === 'build' ? chosenIndex : null } : (busy ? sheets[shape()] : null));
      return sheets;
    }

    /* The planet this shape searched on an earlier visit, searched again
       rather than built again: a reload or a trip to the other shape kept
       its disc (or its places) and its globe. One the server no longer
       has is forgotten, and the sheet starts at Describe. */
    async function revive() {
      const kept = keptSheet(sheets, shape());
      if (!kept || host || busy) return;
      host = { worldId: kept.worldId, key: kept.key, at: kept.at, ...(kept.seed == null ? {} : { seed: kept.seed }) };
      busy = true;
      try {
        show('candidates');
        await search(inputs(), { quiet: true });
      } finally {
        busy = false;
      }
      if (!candidates) {
        host = null;
        el('region-candidates-note').textContent = '';
        show('describe');
        remember();
        return;
      }
      if (kept.step === 'build' && kept.chosen !== null) choose(kept.chosen);
    }

    /* The last visit's size, detail and choices, put back on the sheet. A
       remembered option the sheet no longer offers is left on its default;
       remembered words open their fold, so nothing rides along unseen. */
    function restore() {
      const store = storage();
      let kept = null;
      try { kept = JSON.parse(store?.getItem(STORE_KEY) || 'null'); } catch (_error) { kept = null; }
      fillSetup(kept);
    }

    function fillSetup(kept) {
      if (!kept || typeof kept !== 'object') return;
      const pick = (name, value) => {
        const input = [...(section()?.querySelectorAll(`input[name="${name}"]`) || [])]
          .find(item => item.value === value);
        if (input) input.checked = true;
      };
      const set = (select, value) => {
        if (select && [...select.options].some(option => option.value === value)) select.value = value;
      };
      pick('region-size', kept.size);
      pick('region-level', kept.level);
      for (const [id, key] of [['region-width', 'width'], ['region-height', 'height']]) {
        if (el(id) && kept[key]) el(id).value = kept[key];
      }
      set(el('region-unit'), kept.unit);
      if (kept.disc && typeof kept.disc === 'object') {
        pick('disc-size', kept.disc.size);
        pick('disc-sun', kept.disc.sun);
        set(el('disc-span'), kept.disc.span);
        set(el('disc-edge'), kept.disc.edge);
        set(el('disc-warm'), kept.disc.warm);
        set(el('disc-band'), kept.disc.band);
        set(el('disc-cold'), kept.disc.cold);
        set(el('disc-face-count'), kept.disc.faces || 'one');
        set(el('disc-light'), kept.disc.light);
        set(el('disc-lean'), kept.disc.lean);
        if (el('disc-unaware')) el('disc-unaware').checked = kept.disc.unaware === true;
        for (const name of ['warm', 'band', 'cold']) {
          if (el(`disc-${name}-km`) && kept.disc[`${name}_km`] != null) el(`disc-${name}-km`).value = kept.disc[`${name}_km`];
        }
        if (el('disc-land')) el('disc-land').value = kept.disc.target_land_fraction ?? '';
      }
      syncDiscSun();
      set(el('region-latitude'), kept.latitude_band);
      set(el('region-host-shape'), kept.host_shape);
      syncHostShape();
      for (const select of section()?.querySelectorAll('[data-region-choice]') || []) {
        set(select, (kept.choices || {})[select.dataset.regionChoice]);
      }
      rolled = Array.isArray(kept.rolled) ? kept.rolled.filter(name => typeof name === 'string') : [];
      sheets = keepSheet(kept.sheets, '', null);
      const words = el('region-brief');
      if (words && typeof kept.brief === 'string') words.value = kept.brief;
      if (words?.value.trim() && el('region-words')) el('region-words').open = true;
      // A remembered star and orbit opens its fold too, and loads with it.
      if (kept.orbit && typeof kept.orbit === 'object' && !Array.isArray(kept.orbit)) {
        orbitPending = { ...kept.orbit };
        if (Object.keys(orbitPending).length && el('region-orbit')) el('region-orbit').open = true;
      }
      const box = el('region-custom');
      if (box) box.hidden = section()?.querySelector('input[name="region-size"]:checked')?.value !== 'custom';
    }

    function postCosted(url, body, costId) {
      const costs = win.AtlasJobCosts;
      return costs ? costs.start(asked => postJson(asked.estimate_only ? `${url}?estimate=1` : url, asked), body,
        said => costs.display(el(costId), said)) : postJson(url, body);
    }

    async function postJson(url, body) {
      const response = await win.fetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}),
      });
      let data = {};
      try { data = await response.json(); } catch (_error) { data = {}; }
      return { ok: response.ok, status: response.status, body: data };
    }

    function status(id, text, tone = '') {
      const line = el(id);
      if (!line) return;
      line.textContent = text || '';
      if (tone) line.dataset.tone = tone; else delete line.dataset.tone;
    }

    // -- the step on screen ------------------------------------------------

    function show(step) {
      const host_ = section();
      if (!host_) return;
      host_.dataset.regionStep = step;
      const find = el('btn-region-find');
      if (find) find.dataset.tip = shape() === 'disc'
        ? t('Build the globe used to make your disc and preview the result.')
        : t('Build a planet and find the places that match this region.');
      for (const stage of host_.querySelectorAll('[data-region-stage]')) {
        stage.hidden = stage.dataset.regionStage !== step;
      }
      for (const button of host_.querySelectorAll('.create-region-step')) {
        const go = button.dataset.regionGo;
        // A disc is fully described by its defaults, so its next step is
        // open from the start and does what Make the disc does: that button
        // sits below the fold of a laptop window, and the step bar's "Your
        // disc" stood greyed out above it.
        const disc = host_.dataset.regionShape === 'disc';
        const name = go === 'describe' ? 'Describe' : go === 'build' ? 'Build'
          : disc ? 'Your disc' : 'Choose a place';
        button.dataset.tip = t('Open the {step} step to review your choices.', {step: t(name)});
        const discNext = disc && (go === 'candidates'
          || (go === 'build' && candidates?.candidates?.length));
        button.disabled = !(go === 'describe' || (go === 'candidates' && (candidates || host))
          || discNext || (go === 'build' && chosen));
        if (go === step) button.setAttribute('aria-current', 'step');
        else button.removeAttribute('aria-current');
      }
    }

    /* The sheet is on screen while Create's route is a region or a disc;
       moving between the two starts the sheet afresh in the other's shape. */
    function sync() {
      const host_ = section();
      const view = tab();
      if (!host_ || !view) return;
      const path = view.dataset.createPath;
      const on = (path === 'region' || path === 'disc')
        && view.dataset.createRouteState !== 'asking' && view.dataset.createRouteState !== 'loading';
      const wanted = path === 'disc' ? 'disc' : 'region';
      const reshaped = on && host_.dataset.regionShape !== wanted;
      if (host_.hidden === !on && !reshaped) return;
      host_.hidden = !on;
      if (reshaped && !busy) {
        // The shape left keeps its planet for the next visit to it (with
        // none on screen, what it kept stays as it was).
        if (host) remember();
        host_.dataset.regionShape = wanted;
        host = null;
        candidates = null;
        chosen = null;
        chosenIndex = null;
        plan = null;
        appliedWords = '';
        host_.dataset.regionStep = 'describe';
        if (el('region-candidates')) el('region-candidates').innerHTML = '';
        setWay('describe');
      }
      if (on) {
        show(host_.dataset.regionStep || 'describe');
        schedulePlan();
        revive();
      }
    }

    // -- Describe ----------------------------------------------------------

    function schedulePlan() {
      if (planTimer) win.clearTimeout(planTimer);
      planTimer = win.setTimeout(() => { planTimer = 0; readPlan(); }, PLAN_DELAY_MS);
    }

    async function readPlan() {
      const version = ++planVersion;
      const asked = inputs();
      const { ok, body } = await postJson('/api/region-world/plan', asked).catch(() => ({ ok: false, body: {} }));
      if (version !== planVersion) return;
      // The words this plan read, so they are applied only to themselves.
      if (ok) body.askedBrief = asked.brief || '';
      if (!ok) {
        plan = null;
        status('region-describe-status', body.error || t('That size cannot be planned.'), 'error');
        renderPlan();
        return;
      }
      plan = body;
      if (el('region-describe-status')?.dataset.tone === 'error') status('region-describe-status', '');
      renderPlan();
      // A Build step put back from the last visit was drawn before this.
      if (chosen) renderBuildFacts();
    }

    /* The words of a disc's brief choose its settings (world/disc_worlds.py
       read_words), once each time they change: a menu moved after that is
       the author's. */
    let appliedWords = '';
    function applyWords() {
      const words = plan?.words;
      const text = String(el('region-brief')?.value || '').trim();
      // A plan read for earlier words waits for the one read for these.
      if (shape() !== 'disc' || !words || text === appliedWords || plan.askedBrief !== text) return;
      appliedWords = text;
      const settings = words.settings || {};
      const radio = (name, value) => {
        const input = section()?.querySelector(`input[name="${name}"][value="${value}"]`);
        if (input) input.checked = true;
      };
      if (settings.sun) radio('disc-sun', settings.sun);
      // A coin-flip or a sun circling the edge is a two-sided disc's light.
      if ((settings.faces === 'two' || settings.light) && el('disc-face-count')) el('disc-face-count').value = 'two';
      if (settings.light && el('disc-light')) el('disc-light').value = settings.light;
      if (settings.unaware === 'yes' && el('disc-unaware')) {
        el('disc-face-count').value = 'two';
        el('disc-unaware').checked = true;
      }
      if (settings.span && el('disc-span')) el('disc-span').value = settings.span;
      if (settings.edge && el('disc-edge')) el('disc-edge').value = settings.edge;
      if (settings.warm && el('disc-warm')) el('disc-warm').value = settings.warm;
      if (settings.cold && el('disc-cold')) el('disc-cold').value = settings.cold;
      syncDiscSun();
      if (Object.keys(settings).length) {
        remember();
        schedulePlan();
      }
    }

    function applyRegionChoices() {
      const options = shape() === 'region' ? plan?.reading?.suggested_choices : null;
      for (const select of section()?.querySelectorAll('[data-region-choice]') || []) {
        const key = select.dataset.regionChoice;
        if (inferredChoices.delete(key)) select.value = 'any';
        if (!options?.[key] || explicitChoices.has(key) || select.value !== 'any') continue;
        if ([...select.options].some(option => option.value === options[key])) {
          select.value = options[key];
          inferredChoices.add(key);
        }
      }
    }

    function footprint() {
      const figure = el('region-footprint');
      if (!figure) return;
      const { size, width, height, unit } = sizeBody();
      const side = size === 'continent' ? 3000 : parseFloat(size) * KM_PER_MI;
      const w = size ? side : width * (unit === 'mi' ? KM_PER_MI : 1);
      const h = size ? side : height * (unit === 'mi' ? KM_PER_MI : 1);
      figure.hidden = shape() === 'disc' || !(w > 0 && h > 0);
      if (figure.hidden) return;
      // Fit the outline, then draw a ruler in the author's distance units.
      const scale = Math.min(164 / w, 60 / h);
      const rect = figure.querySelector('rect');
      rect.setAttribute('x', (176 - w * scale) / 2);
      rect.setAttribute('y', (64 - h * scale) / 2);
      rect.setAttribute('width', w * scale);
      rect.setAttribute('height', h * scale);
      const bar = w / 2;
      figure.querySelector('path').setAttribute('d', `M${88 - bar * scale / 2} 74v6h${bar * scale}v-6`);
      figure.querySelector('figcaption').textContent = dimensionsText(w, h) + ' · ' +
        t('Scale bar') + ' ' + distanceText(bar, 1);
    }

    function renderSizeLabels() {
      footprint();
      for (const label of section()?.querySelectorAll('[data-region-preset-mi]') || []) {
        const km = Number(label.dataset.regionPresetMi) * KM_PER_MI;
        label.textContent = dimensionsText(km, km);
      }
      const continent = el('region-continent-size');
      if (continent) {
        // The static translation is a fallback until the region workspace loads.
        continent.removeAttribute('data-i18n');
        continent.textContent = t('About {size} across', { size: distanceText(3000) });
      }
    }

    /* The disc from above as the plan places its rings: its climate hub to
       rim, its Edge and its sun, with a key of the zones it has. */
    function drawDisc() {
      const holder = el('disc-preview');
      const previews = globalThis.AtlasShapePreviews;
      if (!holder || !previews) return;
      const disc = shape() === 'disc' ? plan?.disc : null;
      holder.hidden = !disc;
      if (!disc) return;
      const zones = previews.drawDisc(holder, disc);
      const key = el('disc-preview-key');
      key.replaceChildren(...previews.discLegend(zones).map(([zone, label]) => {
        const item = doc.createElement('li');
        const swatch = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
        swatch.setAttribute('viewBox', '0 0 12 12');
        swatch.setAttribute('aria-hidden', 'true');
        const dot = doc.createElementNS('http://www.w3.org/2000/svg', 'circle');
        Object.entries({ cx: 6, cy: 6, r: 6, class: `shape-preview-zone-${zone}` })
          .forEach(([name, value]) => dot.setAttribute(name, String(value)));
        swatch.append(dot);
        const words = doc.createElement('span');
        words.textContent = t(label);
        item.append(swatch, words);
        return item;
      }));
      if (disc.faces === 'two') {
        const item = doc.createElement('li');
        item.textContent = t('Two faces: each face has its own light');
        key.append(item);
      }
    }

    function renderPlan() {
      applyWords();
      applyRegionChoices();
      renderSizeLabels();
      for (const card of section()?.querySelectorAll('[data-level]') || []) {
        const model = plan ? levelModel(plan.levels?.[card.dataset.level]) : null;
        card.querySelector('.region-level-cell').textContent = model ? model.cell : '';
        card.querySelector('.region-level-estimate').textContent = model ? model.estimate : '';
        card.dataset.refused = String(Boolean(model?.refused));
      }
      const note = el('region-host-note');
      if (note) {
        note.textContent = !plan ? '' : shape() === 'disc'
          ? t('Its globe is built first as a {tier} world ({time}); the disc is its cap round the pole, laid flat and built at the detail you choose.', {
            tier: t(TIER_NAMES[plan.host?.tier] || 'Sketch'), time: timeText(plan.host?.seconds) })
          : t('Its planet is built first as a {tier} world ({time}, {cells}); the region is then searched for on it and built at the detail you choose.', {
            tier: t(TIER_NAMES[plan.host?.tier] || 'Sketch'), time: timeText(plan.host?.seconds),
            cells: cellText(Number(plan.host?.cell_km) * 1000) });
      }
      // What the disc's climate will be, from its sun, its span and where
      // its warm ring falls.
      const climate = el('disc-climate-note');
      if (climate) {
        climate.textContent = (Array.isArray(plan?.climate_words) ? plan.climate_words
          : [plan?.climate_says, plan?.climate_band_says].filter(Boolean).map(key => ({ key, values: {} })))
          .map(said => t(said.key, said.values || {})).join(' ');
      }
      drawDisc();
      const reading = el('region-reading');
      if (reading && shape() === 'disc') {
        const asks = [...(plan?.words?.asks || []).map(ask => t(ask.says)),
          ...(plan?.reading?.asks || []).filter(ask => ask.kind !== 'land' && ask.kind !== 'latitude')
            .map(ask => askLabel(ask))];
        reading.innerHTML = !plan ? '' : asks.length
          ? `${escapeHtml(t('Read as:'))} <b>${asks.map(escapeHtml).join(' · ')}</b>` : '';
      } else if (reading) {
        const asks = (plan?.reading?.asks || []).filter(ask => ask.kind !== 'land');
        reading.innerHTML = !plan ? '' : asks.length
          ? `${escapeHtml(t('Read as:'))} <b>${asks.map(ask => escapeHtml(askLabel(ask))).join(' · ')}</b>`
          : escapeHtml(t('Nothing here says where it lies yet: CartoVox will look for good land anywhere.'));
      }
      const unread = el('region-unread');
      if (unread) {
        const words = shape() === 'region' ? plan?.reading?.unread_words || [] : [];
        unread.hidden = words.length === 0;
        unread.textContent = words.length ? t('Not read from your brief: {words}', { words: words.join(' · ') }) : '';
      }
      const notes = el('region-conflicts');
      if (notes) {
        const rows = plan?.reading?.conflicts || [];
        notes.hidden = !rows.length;
        notes.innerHTML = rows.map(row => `<li>${escapeHtml(conflictText(row))}</li>`).join('');
      }
    }

    function onSizeChange() {
      const custom = section()?.querySelector('input[name="region-size"]:checked')?.value === 'custom';
      const box = el('region-custom');
      if (box) box.hidden = !custom;
      schedulePlan();
    }

    // -- Choose a place ------------------------------------------------------

    /* What the host planet is built from: the polity is the region's
       own, read when it is built, so a change to it keeps the planet; a
       new star or orbit builds it again. */
    function hostKey(values) {
      const { polity: _polity, ...steering } = values.choices || {};
      // A disc's Edge is drawn, not built: a new one keeps its globe.
      const { edge: _edge, ...disc } = values.disc || {};
      // A disc's own seed builds its globe again; none keeps the key as it was.
      const seed = values.shape === 'disc' ? discSeed() : null;
      return JSON.stringify([values.brief, plan?.host?.tier || '', steering, values.orbit || {},
        values.shape || 'region', disc, ...(seed === null ? [] : [seed])]);
    }

    function progress(barId, stepId, data) {
      const bar = el(barId);
      if (bar) bar.style.width = `${Math.max(0, Math.min(100, Number(data?.progress) || 0))}%`;
      if (data?.current_step) {
        const line = el(stepId);
        if (line) line.textContent = (globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.current_step, data.current_step) ?? data.current_step);
      }
    }

    /* Follow a job on this sheet until it ends, and in the build dock too
       when `dock`: the region's own build is, its planet is not (the planet
       is part of the region world, never a world of its own, so no "world
       ready" for it). Resolves with its last status (and the world's new
       id, if its folder took its name). The region's own build is the
       full-screen reveal too (generation-runner.js), like any world's. */
    function follow(worldId, kind, barId, stepId, { dock = true, picture = '' } = {}) {
      return new Promise(resolve => {
        let id = worldId;
        let done = false;
        const finish = data => {
          if (done) return;
          done = true;
          if (pollTimer) win.clearTimeout(pollTimer);
          pollTimer = 0;
          resolve({ ...data, world_id: data?.world_id || id });
        };
        if (dock) {
          bridge().pollGenerationLogs?.(worldId, {
            kind, reveal: true, openingPicture: picture,
            onComplete: finish, onFailure: finish, onCancel: finish,
          });
        }
        const tick = async () => {
          pollTimer = 0;
          if (done) return;
          try {
            const response = await win.fetch(`/api/generate/status?world_id=${encodeURIComponent(id)}&since=999999`);
            const data = await response.json();
            if (data.moved_from === id && data.world_id) id = data.world_id;
            if (building && building.worldId === worldId) building.currentId = id;
            progress(barId, stepId, data);
            if (['completed', 'failed', 'cancelled'].includes(data.status)) { finish(data); return; }
          } catch (_error) { /* the next tick retries */ }
          if (!done) pollTimer = win.setTimeout(tick, POLL_MS);
        };
        pollTimer = win.setTimeout(tick, POLL_MS);
      });
    }

    async function find() {
      if (busy) return;
      // A disc's land share or seed that is out of range is shown, not sent.
      if (shape() === 'disc') {
        const wrong = ['disc-land', 'disc-seed'].map(el).find(field => field && !field.checkValidity());
        if (wrong) {
          wrong.reportValidity();
          return;
        }
      }
      const values = inputs();
      const chosenLevel = plan?.levels?.[values.level];
      if (chosenLevel && chosenLevel.estimate?.fits === false) {
        status('region-describe-status', chosenLevel.estimate.refusal?.message || t('Too large for this machine'), 'error');
        return;
      }
      busy = true;
      el('btn-region-find')?.setAttribute('aria-busy', 'true');
      chosen = null;
      candidates = null;
      el('region-candidates').innerHTML = '';
      try {
        if (!host || host.key !== hostKey(values)) {
          // The planet searched for the last choices goes with them.
          const replaces = host?.worldId || pendingReplace;
          pendingReplace = null;
          host = null;
          const name = String(el('region-name')?.value || '').trim();
          const seed = values.shape === 'disc' ? discSeed() : null;
          status('region-describe-status', t('Building its planet…'));
          const { ok, body } = await postCosted('/api/region-world/host', {
            ...values, ...(seed === null ? {} : { seed }), ...(name ? { name } : {}), ...(replaces ? { replaces } : {}) }, 'region-host-cost');
          if (!ok) {
            status('region-describe-status', win.AtlasJobCosts?.text(body.cost, 'error') || body.error || t('The planet could not be started.'), 'error');
            return;
          }
          show('candidates');
          building = { worldId: body.world_id, currentId: body.world_id };
          holdWhileBuilding(true);
          const cancel = el('btn-region-host-cancel');
          if (cancel) cancel.disabled = false;
          el('region-host-progress').hidden = false;
          el('region-candidates-note').textContent = shape() === 'disc'
            ? t('Building its globe as a {tier} world. The disc appears here when it is ready.', {
              tier: t(TIER_NAMES[plan?.host?.tier] || 'Sketch') })
            : t('Building a {tier} planet to match your choices. The places that fit appear here when it is ready.', {
              tier: t(TIER_NAMES[plan?.host?.tier] || 'Sketch') });
          const ended = await follow(body.world_id, 'generation', 'region-host-bar', 'region-host-step',
            { dock: false });
          building = null;
          holdWhileBuilding(false);
          el('region-host-progress').hidden = true;
          if (ended.status === 'cancelled') {
            // The unfinished planet is deleted on the server; the brief is
            // as it was, ready to be changed and searched for again.
            el('region-candidates-note').textContent = '';
            show('describe');
            status('region-describe-status', t('The planet was cancelled.'));
            return;
          }
          if (ended.status !== 'completed') {
            el('region-candidates-note').textContent = ended.error || t('The planet could not be built.');
            return;
          }
          host = { worldId: ended.world_id, key: hostKey(values), at: Date.now(),
            ...(Number.isInteger(body.seed) ? { seed: body.seed } : {}) };
        }
        show('candidates');
        await search(values);
      } finally {
        busy = false;
        holdWhileBuilding(false);
        el('btn-region-find')?.removeAttribute('aria-busy');
        remember();
        const line = el('region-describe-status');
        if (line && line.dataset.tone !== 'error' && line.textContent !== t('The planet was cancelled.')) {
          status('region-describe-status', '');
        }
      }
    }

    /* While the planet (a disc's globe) is built, Back and Another disc wait
       for it: the build's own Cancel is the way out of it. */
    function holdWhileBuilding(held) {
      for (const id of ['btn-region-back-to-describe', 'btn-disc-another']) {
        const button = el(id);
        if (button) button.disabled = Boolean(held);
      }
    }

    /* Another disc: a new globe from the same choices, on a new seed. */
    async function another() {
      if (busy || shape() !== 'disc') return;
      const replaces = host?.worldId;
      host = null;
      // A new seed: the one set would only make the same disc again.
      if (el('disc-seed')) el('disc-seed').value = '';
      // The globe searched for these choices goes with them when the next
      // one is asked for (post_region_world_host "replaces").
      if (replaces) pendingReplace = replaces;
      await find();
    }
    let pendingReplace = null;

    /* Stop the planet being built through the build dock's own cancel: the
       server deletes its folder, and the sheet goes back to Describe. */
    async function cancelHost() {
      if (!building) return;
      const button = el('btn-region-host-cancel');
      if (button) button.disabled = true;
      status('region-host-step', t('Stopping…'));
      const { ok, body } = await postJson('/api/generate/cancel', { world_id: building.currentId })
        .catch(() => ({ ok: false, body: {} }));
      if (!ok && building && button) {
        button.disabled = false;
        status('region-host-step', body.error || t('The planet could not be stopped.'), 'error');
      }
    }

    async function search(values, { quiet = false } = {}) {
      el('region-candidates-note').textContent = t('Looking for places that fit…');
      const { ok, body } = await postJson(`/api/worlds/${encodeURIComponent(host.worldId)}/region-world/candidates`, values)
        .catch(() => ({ ok: false, body: {} }));
      if (!ok) {
        el('region-candidates-note').textContent = quiet ? '' : body.error || t('The planet could not be searched.');
        return;
      }
      candidates = body;
      renderCandidates();
      show('candidates');
    }

    function renderCandidates() {
      const list = el('region-candidates');
      if (!list || !candidates) return;
      if (shape() === 'disc') {
        const row = (candidates.candidates || [])[0];
        el('region-candidates-note').textContent = row
          ? t('A disc {size} km across, laid flat from its globe. Choose it to build it, or ask for another disc.', { size: discSize() })
          : t('The disc could not be read from its globe.');
        // A two-sided disc shows both faces: the front, and the back as seen
        // standing on it (world/disc_faces.py).
        const back = row?.back;
        list.innerHTML = row ? `<li><button type="button" class="region-candidate${back ? ' disc-two-faces' : ''}" data-region-candidate="0" aria-pressed="false">
          ${back ? `<span class="disc-face-previews"><img src="${escapeHtml(row.preview)}" alt="${escapeHtml(t('The front'))}"><img src="${escapeHtml(back.preview)}" alt="${escapeHtml(t('The back'))}"></span>`
            : `<img src="${escapeHtml(row.preview)}" alt="${escapeHtml(t('The disc'))}">`}
          <span class="region-candidate-head"><strong>${escapeHtml(t('The disc'))}</strong>${Number.isInteger(host?.seed) ? `<span class="region-candidate-score">${escapeHtml(t('Seed {seed}', { seed: host.seed }))}</span>` : ''}</span>
          <span class="region-candidate-facts">${escapeHtml(back ? `${t('The front')}: ${discModel(row).facts}` : discModel(row).facts)}</span>
          ${back ? `<span class="region-candidate-facts">${escapeHtml(`${t('The back')}: ${discModel(back).facts}`)}</span>` : ''}
        </button></li>` : '';
        return;
      }
      const asks = candidates.reading?.asks || [];
      const rows = candidates.candidates || [];
      el('region-candidates-note').textContent = rows.length
        ? t('{count} places of {size} on its planet, best first. The square on each is the region; the ground round it is a quick preview refined from the planet.', {
          count: rows.length, size: dimensionsText(candidates.size.width_km, candidates.size.height_km) })
        : t('No land on this planet fits a region of this size. Try a smaller size or other choices.');
      list.innerHTML = rows.map((row, index) => {
        const model = candidateModel(row, asks);
        return `<li><button type="button" class="region-candidate" data-region-candidate="${index}" aria-pressed="false">
          <img src="${escapeHtml(row.preview)}" alt="${escapeHtml(t('Place {rank} on the planet', { rank: row.rank }))}">
          <span class="region-candidate-head"><strong>${escapeHtml(t('Place {rank}', { rank: row.rank }))}</strong>${model.fit ? `<span class="region-candidate-score">${escapeHtml(model.fit)}</span>` : ''}</span>
          <span class="region-candidate-facts">${escapeHtml(model.facts)}</span>
          <ul class="region-candidate-meets">${model.meets.map(item => `<li data-met="${item.met}">${escapeHtml(item.met ? '✓ ' : '· ')}${escapeHtml(item.label)}</li>`).join('')}</ul>
        </button></li>`;
      }).join('');
    }

    function choose(index) {
      const row = candidates?.candidates?.[index];
      if (!row) return;
      chosen = row;
      chosenIndex = index;
      for (const button of el('region-candidates').querySelectorAll('[data-region-candidate]')) {
        button.setAttribute('aria-pressed', String(Number(button.dataset.regionCandidate) === index));
      }
      renderBuildFacts();
      status('region-build-step', '');
      show('build');
      remember();
    }

    function discCard(face) {
      return {workshop:'disc',host:host.worldId,face};
    }
    function faceList() {
      return chosen?.back ? ['front','back'] : ['front'];
    }
    function renderDiscActions() {
      const actions=el('disc-shape-actions');
      if (!actions) return;
      actions.hidden=shape()!=='disc';
      if (actions.hidden) return;
      const editor=win.AtlasWorkshopShape;
      actions.replaceChildren(...faceList().map(face=>{
        const button=document.createElement('button');
        button.type='button';
        button.className='btn btn-ghost btn-sm';
        button.dataset.shapeFace=face;
        const card=discCard(face);
        const current=editor.accepted(card);
        button.title=t('Move land or paint coasts before building.');
        button.textContent=[t('Shape'),chosen.back && (face==='back'?t('The back'):t('The front')),
          current && t('Edited')].filter(Boolean).join(' · ');
        if (current) el('region-build-preview').src=current.picture;
        button.onclick=()=>editor.open(button,card,()=>{
          renderBuildFacts();
          actions.querySelector('[data-shape-face="'+face+'"]')?.focus();
        });
        return button;
      }));
    }

    function renderBuildFacts() {
      const row = chosen;
      const values = inputs();
      const levelPlan = plan?.levels?.[values.level];
      el('region-build-preview').src = row.preview;
      renderDiscActions();
      const facts = shape() === 'disc' ? [
        [t('Size'), t('A disc {size} km across', { size: discSize() })],
        [t('Detail'), `${t(LEVEL_NAMES[values.level])} · ${levelPlan ? cellText(levelPlan.cell_m) : ''}`],
        [t('Climate'), discModel(row).facts],
        ...(Number.isInteger(host?.seed) ? [[t('Seed'), String(host.seed)]] : []),
        [t('Estimate'), levelPlan ? levelModel(levelPlan).estimate : ''],
      ] : [
        [t('Size'), dimensionsText(candidates.size.width_km, candidates.size.height_km)],
        [t('Detail'), `${t(LEVEL_NAMES[values.level])} · ${levelPlan ? cellText(levelPlan.cell_m) : ''}`],
        [t('Where'), latLonText(row.lat, row.lon)],
        [t('Estimate'), levelPlan ? levelModel(levelPlan).estimate : ''],
      ];
      el('region-build-facts').innerHTML = facts.map(([label, value]) => `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('');
    }

    // -- Build -------------------------------------------------------------

    async function build() {
      if (busy || !chosen || !host) return;
      busy = true;
      const button = el('btn-region-build');
      button?.setAttribute('aria-busy', 'true');
      try {
        const values = inputs();
        const name = String(el('region-name')?.value || '').trim();
        let worldId=host.worldId;
        if (values.shape==='disc') {
          const edits={};
          for (const face of faceList()) {
            const saved=win.AtlasWorkshopShape.accepted(discCard(face));
            if (saved) edits[face]=saved.accepted;
          }
          if (Object.keys(edits).length) {
            const copy=await postCosted('/api/region-world/host', {
              ...values,name,shape_host:worldId,workshop_shapes:edits,
            }, 'region-build-cost');
            el('region-build-progress').hidden=false;
            if (!copy.ok) {
              status('region-build-step', t('The planet could not be started.'), 'error');
              return;
            }
            const finished=await follow(copy.body.world_id,'generation','region-build-bar','region-build-step',{dock:false});
            if (finished.status!=='completed') {
              status('region-build-step', finished.error || t('The planet could not be built.'), 'error');
              return;
            }
            worldId=finished.world_id;
          }
        }
        const { ok, body } = await postCosted(`/api/worlds/${encodeURIComponent(worldId)}/region-world`, {
          ...values, lat: chosen.lat, lon: chosen.lon, ...(name ? { name } : {}),
        }, 'region-build-cost');
        if (!ok) {
          status('region-build-step', win.AtlasJobCosts?.text(body.cost, 'error') || body.error || t('The region could not be started.'), 'error');
          return;
        }
        el('region-build-progress').hidden = false;
        if (body.status !== 'ready') {
          status('region-build-step', t('Building the region…'));
          // The reveal opens on the chosen card until the first tiles land.
          const ended = await follow(worldId, 'region_map', 'region-build-bar', 'region-build-step',
            { picture: chosen.preview });
          if (ended.status !== 'completed') {
            status('region-build-step', ended.status === 'cancelled' ? t('The region was stopped; its finished tiles are kept.')
              : (ended.error || t('The region could not be built.')), 'error');
            return;
          }
        }
        status('region-build-step', t('The region is ready. Opening it…'));

        // A finished region world starts this sheet afresh next time.
        host = null;
        candidates = null;
        chosen = null;
        chosenIndex = null;
        remember();
        await bridge().reloadWorld?.(worldId);
      } finally {
        busy = false;
        button?.removeAttribute('aria-busy');
      }
    }

    // -- Draw it -----------------------------------------------------------

    /* Described, the sheet finds places on a planet; drawn, its size,
       latitude, and the words its choices and brief stand for, carry to
       the blank canvas (import-workshop.js "A region at its true size"). */
    function setWay(way) {
      const host_ = section();
      if (!host_) return;
      host_.dataset.regionWay = way === 'draw' ? 'draw' : 'describe';
      el('btn-region-way-describe')?.setAttribute('aria-pressed', String(way !== 'draw'));
      el('btn-region-way-draw')?.setAttribute('aria-pressed', String(way === 'draw'));
    }

    // Whether the canvas was opened for a region and still owes its size.
    let drawStarted = false;

    /* The size the canvas's map shows: a preset in miles follows the
       canvas's own shape there (2 : 1), a continent is 3,000 km across it,
       and the author's own size is kept as they gave it. */
    function drawnSize(values) {
      if (['50mi', '100mi', '300mi', '1000mi'].includes(values.size)) return { size: values.size };
      if (values.size === 'continent') return { size: 'custom', width: 3000, height: 1500, unit: 'km' };
      return { size: 'custom', width: values.width, height: values.height, unit: values.unit };
    }

    async function draw() {
      const values = inputs();
      // The words the choices stand for, read with the sheet as it is now.
      const chosen = Object.keys(values.choices).length > 0;
      if (chosen) await readPlan();
      const words = chosen ? (plan?.reading?.words || values.brief) : values.brief;
      drawStarted = true;
      doc.dispatchEvent(new win.CustomEvent('atlas:region-draw', {
        detail: { ...drawnSize(values), latitude_band: values.latitude_band } }));
      const own = el('import-region-brief');
      if (own && words) own.value = words;
      win.AtlasCreateWorkspaceController?.chooseSegment?.('draw');
      // The canvas door is bound with the workshop; it opens once the route
      // has changed under it.
      win.setTimeout(() => el('btn-draw-world')?.click(), 0);
    }

    /* Leaving Draw for any other route drops the region it was opened for. */
    function syncDraw() {
      const path = tab()?.dataset.createPath || '';
      if (!drawStarted || path === 'draw' || path === 'import') return;
      drawStarted = false;
      doc.dispatchEvent(new win.CustomEvent('atlas:region-draw', { detail: null }));
    }

    // -- Surprise me -----------------------------------------------------------

    /* The menus a roll may set: the region's or the disc's, without the
       planet or its seasons (an exotic planet is a choice to make, not a surprise). */
    function rollableMenus() {
      const disc = shape() === 'disc';
      return [...(section()?.querySelectorAll('[data-region-choice]') || [])]
        .filter(select => !['planet', 'seasons'].includes(select.dataset.regionChoice)
          && !(disc && select.closest('.region-only')));
    }

    /* Rolls the menus on Any (and the last roll's), then asks the plan
       whether two of them contradict each other; a few rolls are tried for
       a set without a contradiction before the last one is kept. */
    async function surprise() {
      const menus = rollableMenus();
      const start = menus.map(select => ({
        name: select.dataset.regionChoice, value: select.value,
        options: [...select.options].map(option => option.value),
      }));
      let roll = rollChoices(start, rolled);
      if (!roll.rolled.length) {
        status('region-surprise-note', t('Every menu is your own choice. Set one back to Any and Surprise me rolls it.'));
        return;
      }
      const button = el('btn-region-surprise');
      if (button) button.disabled = true;
      const put = values => {
        for (const select of menus) {
          if (select.dataset.regionChoice in values) select.value = values[select.dataset.regionChoice];
        }
      };
      try {
        for (let attempt = 0; attempt < 6; attempt += 1) {
          put(roll.values);
          const { ok, body } = await postJson('/api/region-world/plan', inputs())
            .catch(() => ({ ok: false, body: {} }));
          if (!ok || !(body.reading?.conflicts || []).length) break;
          roll = rollChoices(start, rolled);
        }
      } finally {
        if (button) button.disabled = false;
      }
      rolled = roll.rolled;
      const said = menus.filter(select => rolled.includes(select.dataset.regionChoice))
        .map(select => `${select.closest('label')?.querySelector('span')?.textContent.trim() || ''}: ${
          select.selectedOptions?.[0]?.textContent.trim() || select.value}`);
      status('region-surprise-note', t('Rolled {list}. Menus you set yourself are kept; Surprise me again rolls these.',
        { list: said.join(' · ') }));
      remember();
      schedulePlan();
    }

    // -- wiring --------------------------------------------------------------

    function onClick(event) {
      const go = event.target.closest?.('[data-region-go]');
      if (go && !go.disabled && go.dataset.regionGo === 'candidates' && !(candidates || host)) {
        find();
        return;
      }
      // A disc has the one candidate: Build takes it.
      if (go && !go.disabled && go.dataset.regionGo === 'build' && !chosen) {
        choose(0);
        return;
      }
      if (go && !go.disabled) { show(go.dataset.regionGo); remember(); return; }
      const card = event.target.closest?.('[data-region-candidate]');
      if (card) { choose(Number(card.dataset.regionCandidate)); return; }
      if (event.target.closest?.('#btn-region-way-describe')) { setWay('describe'); return; }
      if (event.target.closest?.('#btn-region-way-draw')) { setWay('draw'); return; }
      if (event.target.closest?.('#btn-region-draw')) { draw(); return; }
      if (event.target.closest?.('#btn-region-find')) { find(); return; }
      if (event.target.closest?.('#btn-region-surprise')) { surprise(); return; }
      if (event.target.closest?.('#btn-disc-another')) { another(); return; }
      if (event.target.closest?.('#btn-region-host-cancel')) { cancelHost(); return; }
      if (event.target.closest?.('#btn-region-build')) build();
    }

    function init() {
      if (initialized) return;
      const host_ = section();
      const view = tab();
      if (!host_ || !view) return;
      initialized = true;
      host_.addEventListener('click', onClick);
      host_.addEventListener('change', event => {
        if (event.target.dataset?.regionChoice) {
          const key = event.target.dataset.regionChoice;
          inferredChoices.delete(key);
          explicitChoices.add(key);
        }
        if (event.target.name === 'region-size') onSizeChange();
        // A menu the author moves is theirs: the next roll keeps it.
        if (event.target.dataset?.regionChoice && rolled.includes(event.target.dataset.regionChoice)) {
          rolled = rolled.filter(name => name !== event.target.dataset.regionChoice);
          status('region-surprise-note', '');
        }
        if (['disc-warm', 'disc-band', 'disc-cold', 'disc-face-count', 'disc-light'].includes(event.target.id)) syncDiscSun();
        if (event.target.id === 'region-host-shape') syncHostShape();
        if (event.target.name === 'disc-sun') syncDiscSun();
        // The sun's place is read again too: its climate note and rings
        // follow it (the plan was left on the old sun before).
        if (['region-level', 'region-unit', 'region-latitude', 'disc-size', 'disc-sun'].includes(event.target.name || event.target.id)
          || event.target.dataset?.regionChoice || event.target.dataset?.discSetting) schedulePlan();
        // The Star and orbit's baseline is the chosen planet's.
        if (event.target.id === 'region-planet' && orbit.settingsSchema.length) loadOrbit();
        remember();
      });
      el('region-orbit')?.addEventListener('toggle', () => {
        if (el('region-orbit').open) loadOrbit();
      });
      host_.addEventListener('input', event => {
        if (['region-width', 'region-height', 'region-brief'].includes(event.target.id)) {
          schedulePlan();
          remember();
        }
      });
      const unit = el('region-unit');
      if (unit) unit.value = units()?.current() === 'imperial' ? 'mi' : 'km';
      restore();
      renderSizeLabels();
      if (win.MutationObserver) {
        new win.MutationObserver(() => { sync(); syncDraw(); }).observe(view, {
          attributes: true, attributeFilter: ['data-create-path', 'data-create-route-state'] });
        new win.MutationObserver(() => {
          renderPlan();
          renderCandidates();
          if (chosen) renderBuildFacts();
        }).observe(doc.documentElement, { attributes: true, attributeFilter: ['data-unit-system', 'lang'] });
      }
      setWay('describe');
      sync();
    }

    return Object.freeze({
      inputs, fillSetup, syncDiscSun, init, sync, show, readPlan, find, another, cancelHost, choose, build, setWay, draw, loadOrbit, surprise,
      state: () => ({ plan, host, candidates, chosen, busy, building, orbit: orbitChanges(), shape: shape() }),
    });
  }

  const api = { create, dimensionsText, levelModel, candidateModel, discModel, askLabel, conflictText, timeText, cellText, rollChoices, keptSheet, keepSheet, STORE_KEY, HOST_KEPT_MS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = create(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
