/* The Climate place's Rain and warmth section: more or less rain and warmth
   over the whole planet of a built world.

   A tester asked for a way "to adjust climate post-build, like add in
   rainfall onto the entire globe". Two sliders ask for a change from the
   world as it is now: rainfall in per cent of the planet's water budget and
   temperature in degrees (world/climate_lab.RAINFALL_CHANGE and
   TEMPERATURE_CHANGE). Applying is the Climate Lab's apply: the settings are
   written into the world and it is rebuilt, which for these two keeps the
   terrain to the byte and starts at the climate (world/climate_rebuild.py).
   The finished job brings a review of what changed, before and after.
   On a disc world the panel also moves its warmest ring and widens or
   narrows its warm band (world/disc_worlds.py ring_changes), the same
   rebuild on the same terrain. Created by the Climate controller
   (web/climate-lab.js), which shares its plumbing. */
(function attachAtlasClimateAdjust(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasClimateAdjust = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function climateAdjustModule() {
    'use strict';
    const Units = typeof module !== 'undefined' && module.exports
      ? require('./units.js') : globalThis.AtlasUnits;
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
    const RAINFALL = 'global_rainfall_change_pct';
    const TEMPERATURE = 'global_temperature_change_c';
    // A disc's warmest ring and warm band, as Create's disc sheet offers them.
    const DISC_WARM = 'disc_warm';
    const DISC_BAND = 'disc_band';
    const DISC_COLD = 'disc_cold';
    // Each ring menu, its default and where a distance of the author's own
    // is typed when the menu says "custom".
    const DISC_RINGS = [
      { name: DISC_WARM, key: 'warm', fallback: 'rim' },
      { name: DISC_COLD, key: 'cold', fallback: 'none' },
      { name: DISC_BAND, key: 'band', fallback: 'usual' },
    ];
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    // A rebuild-across-generators notice (world/build_stamp.py), said from
    // the messages saved beside its English.
    // The change's name ("Climate: global rainfall +10%"), said from the
    // message the server sent beside it.
    const changeName = data => globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.label, data.label) ?? data.label;
    const generatorLine = notice => {
      const said = globalThis.AtlasInterfaceLanguage?.sayAll?.(notice) ?? notice;
      return `${said.title}. ${said.detail || ''}`;
    };
    const signed = (value, digits = 0) => {
      const number = Number(value) || 0;
      const text = deviceNumber(Math.abs(number), { maximumFractionDigits: digits });
      return /[1-9]/.test(text) ? `${number < 0 ? '−' : '+'}${text}` : text;
    };
    // How a review row's number is written: a share as a percentage of land.
    function reading(value, unit) {
      if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
      if (unit === 'share of land') {
        return `${deviceNumber((value * 100), { maximumFractionDigits: 1, signDisplay: 'negative' })}%`;
      }
      const text = deviceNumber(value, {
        maximumFractionDigits: unit === 'mm/year' ? 0 : 1, signDisplay: 'negative' });
      if (unit === 'cells') return text;
      return `${text} ${unit === 'mm/year' ? t('mm a year') : unit}`;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      const requestConfirmation = context.requestConfirmation || (async () => false);
      const startJob = context.startJob || (() => false);
      // The Climate place's footer reads what is pending from here.
      const onPending = context.onPending || (() => {});
      const el = id => doc.getElementById?.(id) || null;
      const ownedListeners = [];
      let initialized = false;
      let settings = null;
      let home = null;
      let settingsVersion = 0;
      let applyVersion = 0;
      // The last review, for the world it was made on: a finished rebuild
      // reopens the world, which would otherwise clear it.
      let review = null;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      /* The world's disc, when it is a built disc world. */
      function worldDisc() {
        const record = state.activeWorldData?.region_world;
        return record?.built && record.disc && state.activeWorldData?.id === state.activeWorldId
          ? record.disc : null;
      }

      /* The author's own seasons (world/author_seasons.py): the menu names
         the part of the year that is kept, the slider how much of the swing
         round it is left. The world's own come with its settings. */
      function seasonsNow() {
        const strength = Number(settings?.season_strength ?? 1);
        return { strength: Number.isFinite(strength) ? strength : 1, hold: settings?.season_hold || 'year' };
      }

      function seasonsAsked() {
        const menu = el('climate-adjust-seasons');
        const slider = el('climate-adjust-strength');
        if (!menu || !slider || !settings) return null;
        const strength = Number(slider.value) / 100;
        const hold = menu.value === 'own' ? seasonsNow().hold
          : menu.selectedOptions?.[0]?.dataset.hold || 'year';
        return { strength, hold: strength === 1 ? 'year' : hold };
      }

      function showSeasons() {
        const menu = el('climate-adjust-seasons');
        const slider = el('climate-adjust-strength');
        if (!menu || !slider) return;
        const now = seasonsNow();
        slider.value = String(Math.round(now.strength * 100));
        nameSeasons(now.strength, now.hold);
      }

      /* The menu says the ready-made choice the two numbers are, or "Your
         own", which is offered only while it is what they are. */
      function nameSeasons(strength, hold) {
        const menu = el('climate-adjust-seasons');
        const options = [...(menu?.options || [])];
        const named = strength === 1 ? options.find(option => option.value === 'earth')
          : options.find(option => option.dataset.hold === hold && Number(option.dataset.strength) === strength);
        const kept = named || (hold !== 'year' && options.find(option => option.dataset.hold === hold)) || null;
        const own = options.find(option => option.value === 'own');
        if (own) own.hidden = Boolean(kept);
        if (menu) menu.value = kept ? kept.value : 'own';
      }

      function pickSeasons() {
        const option = el('climate-adjust-seasons')?.selectedOptions?.[0];
        if (option?.dataset.strength) {
          el('climate-adjust-strength').value = String(Math.round(Number(option.dataset.strength) * 100));
        }
        sync();
      }

      function slideSeasons() {
        const asked = seasonsAsked();
        if (asked) nameSeasons(asked.strength, asked.hold);
        sync();
      }

      function changes() {
        const rain = Number(el('climate-adjust-rain')?.value || 0);
        const warmth = Number(el('climate-adjust-temperature')?.value || 0);
        const out = {};
        if (rain) out[RAINFALL] = rain;
        if (warmth) out[TEMPERATURE] = warmth;
        const seasons = seasonsAsked();
        const now = seasonsNow();
        if (seasons && (seasons.strength !== now.strength
            || (seasons.strength !== 1 && seasons.hold !== now.hold))) {
          out.season_strength = seasons.strength;
          out.season_hold = seasons.hold;
        }
        const disc = worldDisc();
        if (disc) {
          for (const ring of DISC_RINGS) {
            const value = el(`climate-adjust-disc-${ring.key}`)?.value;
            if (!value) continue;
            const km = Number(el(`climate-adjust-disc-${ring.key}-km`)?.value);
            const before = disc[ring.key] || ring.fallback;
            const moved = value !== before
              || (value === 'custom' && Number.isFinite(km) && km !== Number(disc[`${ring.key}_km`]));
            if (!moved) continue;
            out[ring.name] = value;
            if (value === 'custom') out[`${ring.name}_km`] = Number.isFinite(km) ? km : 0;
          }
        }
        return out;
      }

      /* A disc's rings, shown only on a disc and started from its own: a sun
         standing over the hub always warms the hub, so only its band moves. */
      function syncDisc({ fromWorld = false } = {}) {
        const disc = worldDisc();
        const box = el('climate-adjust-disc');
        if (box) box.hidden = !disc;
        if (!disc) return;
        const warm = el('climate-adjust-disc-warm');
        const cold = el('climate-adjust-disc-cold');
        if (fromWorld) {
          for (const ring of DISC_RINGS) {
            const menu = el(`climate-adjust-disc-${ring.key}`);
            if (menu) menu.value = disc[ring.key] || ring.fallback;
            const km = el(`climate-adjust-disc-${ring.key}-km`);
            // A distance starts from the disc's own, else halfway out.
            if (km) km.value = String(Math.round(Number(disc[`${ring.key}_km`]) || Number(disc.rim_km) / 2 || 0));
          }
        }
        const hubSun = disc.sun === 'hub';
        const reason = hubSun ? t('A sun standing over the hub always warms the hub.') : '';
        const setDisabled = globalThis.AtlasInteractionState?.setDisabled;
        for (const menu of [warm, cold]) {
          if (menu && setDisabled) setDisabled(menu, hubSun, reason);
          else if (menu) menu.disabled = hubSun;
        }
        // A cold ring takes the warmest ring's place; a distance of the
        // author's own shows only when its menu asks for one.
        const coldPlaced = (cold?.value || 'none') !== 'none';
        const hide = (id, hidden) => { if (el(id)) el(id).hidden = hidden; };
        hide('climate-adjust-disc-warm-km-field', hubSun || coldPlaced || warm?.value !== 'custom');
        hide('climate-adjust-disc-cold-km-field', hubSun || cold?.value !== 'custom');
        hide('climate-adjust-disc-band-km-field', el('climate-adjust-disc-band')?.value !== 'custom');
        if (warm && coldPlaced && setDisabled) setDisabled(warm, true, t('A cold ring takes the warmest ring’s place.'));
        else if (warm && coldPlaced) warm.disabled = true;
        const note = el('climate-adjust-disc-note');
        if (note) {
          const asked = changes();
          const moved = DISC_RINGS.some(ring => asked[ring.name]);
          note.textContent = hubSun ? reason
            : moved ? t('The climates, seasons and tree line move to the new rings; the ground stays as it is.')
              : t('Where the disc’s warmest ring lies, and how quickly it cools away from it.');
        }
      }

      /* The two readouts and their notes say what the sliders ask for, in
         the world's own numbers once they are known. */
      function sync() {
        const rain = Number(el('climate-adjust-rain')?.value || 0);
        const warmth = Number(el('climate-adjust-temperature')?.value || 0);
        const rainValue = el('climate-adjust-rain-value');
        const warmthValue = el('climate-adjust-temperature-value');
        if (rainValue) rainValue.textContent = `${signed(rain)}%`;
        if (warmthValue) warmthValue.textContent = Units.format('temperature-delta-c', warmth, { sign: true });
        const budget = Number(settings?.global_mean_precip_mm);
        const greenhouse = Number(settings?.atmospheric_greenhouse_c);
        const rainNote = el('climate-adjust-rain-note');
        if (rainNote) {
          rainNote.textContent = Number.isFinite(budget) && budget > 0
            ? (rain ? t('{from} → {to} of rain a year over the planet', {
              from: Units.format('precipitation-mm', budget),
              to: Units.format('precipitation-mm', budget * (1 + rain / 100)) })
              : t('This world: {value} of rain a year over the planet', {
                value: Units.format('precipitation-mm', budget) }))
            : '';
        }
        const warmthNote = el('climate-adjust-temperature-note');
        if (warmthNote) {
          warmthNote.textContent = !Number.isFinite(greenhouse) ? ''
            : warmth ? t('Every temperature {change} (greenhouse warming {from} → {to})', {
              change: Units.format('temperature-delta-c', warmth, { sign: true }),
              from: Units.format('temperature-delta-c', greenhouse), to: Units.format('temperature-delta-c', greenhouse + warmth) })
              : t('This world: greenhouse warming {value}', { value: Units.format('temperature-delta-c', greenhouse, { sign: true }) });
        }
        const strengthValue = el('climate-adjust-strength-value');
        if (strengthValue) strengthValue.textContent = `${deviceNumber(Number(el('climate-adjust-strength')?.value || 0))}%`;
        const seasonsNote = el('climate-adjust-seasons-note');
        if (seasonsNote) {
          const chosen = seasonsAsked();
          seasonsNote.textContent = !chosen ? ''
            : chosen.strength === 1 ? t('Each place keeps the seasons its sun gives it.')
              : chosen.hold === 'winter' ? t('Each place stays near its winter all year. The days still lengthen and shorten: light nights in the summer months, dark days in the winter months.')
                : chosen.hold === 'summer' ? t('Each place stays near its summer all year. The days still lengthen and shorten.')
                  : t('Summer and winter move toward or away from each place’s yearly average. The days still lengthen and shorten.');
        }
        readSeasons();
        syncDisc();
        const asked = Object.keys(changes()).length > 0;
        const reset = el('btn-climate-adjust-reset');
        if (reset) reset.disabled = !asked;
        onPending();
      }

      /* A Real Earth region world: what the asked seasons and warmth make of
         the region's middle, as Create says it before the build. */
      let seasonsRead = '';
      function readSeasons() {
        const line = el('climate-adjust-seasons-reading');
        const asked = seasonsAsked();
        if (!line) return;
        if (!home || !asked) {
          line.hidden = true;
          seasonsRead = '';
          return;
        }
        const warmer = Number(settings.atmospheric_greenhouse_c || 0)
          + Number(el('climate-adjust-temperature')?.value || 0);
        const query = new URLSearchParams({ preset: 'own', lat: home.lat, lon: home.lon, hold: asked.hold,
          strength: asked.strength, warmer: Math.max(-30, Math.min(30, warmer)) }).toString();
        const key = `${query}&${globalThis.document?.documentElement?.lang || ''}`;
        if (key === seasonsRead) return;
        seasonsRead = key;
        setTimeout(async () => {
          if (key !== seasonsRead) return;
          const answer = await request(`/api/real-earth/seasons?${query}`).then(
            response => (response.ok ? response.json() : null)).catch(() => null);
          if (key !== seasonsRead) return;
          const seen = answer?.reading;
          line.hidden = !seen;
          if (!seen) return;
          const degrees = value => Units.format('temperature-c', value);
          line.textContent = `${t('{place}, the coldest month is about {cold} and the warmest about {warm}.', {
            place: t('In the middle of this region'), cold: degrees(seen.coldest_c), warm: degrees(seen.warmest_c) })} ${
            globalThis.AtlasInterfaceLanguage?.say?.(seen.i18n?.note, seen.note) ?? seen.note}`;
        }, 250);
      }

      function reset() {
        for (const id of ['climate-adjust-rain', 'climate-adjust-temperature']) {
          const input = el(id);
          if (input) input.value = '0';
        }
        showSeasons();
        syncDisc({ fromWorld: true });
        sync();
      }

      /* The world's own rainfall budget and greenhouse warming, which the
         notes write the change in. */
      async function load() {
        const worldId = state.activeWorldId;
        if (!worldId || typeof request !== 'function') return;
        const version = ++settingsVersion;
        try {
          const answer = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/climate-seasons?layer=temperature`);
          const data = await answer.json();
          if (!answer.ok || version !== settingsVersion || state.activeWorldId !== worldId) return;
          settings = data.settings && typeof data.settings === 'object' ? data.settings : null;
          home = data.home || null;
        } catch (_error) {
          if (version === settingsVersion) settings = home = null;
        }
        showSeasons();
        sync();
      }

      function renderReview() {
        const host = el('climate-adjust-review');
        if (!host) return;
        const shown = review && review.worldId === state.activeWorldId ? review.data : null;
        if (!shown || !Array.isArray(shown.rows)) {
          host.innerHTML = '';
          return;
        }
        const rows = shown.rows.map(row => `
          <div class="cell-reading"><span>${escapeHtml(t(row.label))}</span>
            <strong>${escapeHtml(reading(row.before, row.unit))} → ${escapeHtml(reading(row.after, row.unit))}</strong></div>`).join('');
        const terrain = shown.terrain_kept
          ? t('The terrain is exactly as it was.')
          : t('The whole world was simulated again, so the terrain was worn again under the new climate.');
        host.innerHTML = `<h5>${escapeHtml(t('What changed'))}</h5>`
          + `<p class="side-note">${escapeHtml(shown.label || '')}</p>${rows}`
          + `<p class="side-note">${escapeHtml(terrain)}</p>`;
      }

      async function apply() {
        const status = el('climate-adjust-status');
        const button = el('btn-climate-adjust-apply');
        const worldId = state.activeWorldId;
        const asked = changes();
        if (!worldId || !Object.keys(asked).length) return;
        const version = ++applyVersion;
        const current = () => initialized && version === applyVersion && state.activeWorldId === worldId;
        const url = `/api/worlds/${encodeURIComponent(worldId)}/climate-apply`;
        const post = body => request(url, { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        if (status) status.textContent = '';
        if (button) button.disabled = true;
        try {
          const answer = await post({ changes: asked, preview: true });
          const data = await answer.json();
          if (!answer.ok) throw new Error(data.error || t('the rebuild could not be planned'));
          if (!current()) return;
          const description = [
            `${changeName(data)}.`,
            data.keeps_terrain
              ? t('The terrain stays exactly as it is. The climate, rivers, lakes, biomes, soils and towns are solved again on it; places keep their names where they are still there, and the world as it is now stays in its history as a restore point.')
              : t('The whole world is simulated again with this setting. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
            globalThis.AtlasInterfaceLanguage?.say?.(data.estimate?.i18n?.text, data.estimate?.text || '')
              ?? (data.estimate?.text || ''),
            data.generator?.title ? generatorLine(data.generator) : '',
          ].filter(Boolean).join(' ');
          if (!await requestConfirmation({
            eyebrow: t('Climate'),
            title: t('Change the climate and rebuild the world?'),
            description,
            confirmLabel: t('Apply and rebuild'),
          })) return;
          if (!current()) return;
          const started = await post({ changes: asked });
          const result = await started.json();
          if (!started.ok) throw new Error(result.error || t('the rebuild could not start'));
          if (!current()) return;
          if (status) status.textContent = t('Rebuilding: {label}.', { label: changeName(result) });
          review = null;
          renderReview();
          startJob(worldId, { kind: 'climate', startText: changeName(result),
            subtitle: t('Climate · rebuild'),
            doneText: t('{label}. A restore point is in this world’s history.', { label: changeName(result) }),
            onComplete: job => {
              const made = job?.outputs?.climate_review;
              if (made) review = { worldId, data: made };
              if (state.activeWorldId === worldId && status) status.textContent = '';
              renderReview();
            },
            onFailure: job => {
              if (current() && status) {
                status.textContent = job?.error || t('The rebuild failed. Check the build window for details.');
              }
            },
            onCancel: () => {
              if (current() && status) status.textContent = t('The rebuild was cancelled.');
            } });
        } catch (error) {
          if (current() && status) status.textContent = error.message;
        } finally {
          sync();
        }
      }

      /* Placed climates are drawn: the Sculptor's Describe a region tool. */
      function describeRegion() {
        const sculptor = el('editor-toolbar');
        if (sculptor && !sculptor.open) el('btn-open-sculptor')?.click();
        doc.querySelector?.('.editor-tool-btn[data-tool="region"]')?.click();
      }

      /* The merged Climate panel is open (web/climate-lab.js owns its
         toggle; this section needs to know whether to read its figures). */
      function isOpen() {
        const panel = el('climate-lab-panel');
        return Boolean(panel) && !panel.classList.contains('hidden');
      }

      /* Opened with the rest of the Climate place: the sliders start from
         the world as it now is and a review stays only on its own world. */
      function open() {
        syncDisc({ fromWorld: true });
        sync();
        renderReview();
        return load();
      }

      /* Another world, or this one rebuilt: the sliders start again from the
         world as it now is, and a review stays only on its own world. */
      async function worldChanged(worldId) {
        if (!initialized || worldId !== state.activeWorldId) return;
        settingsVersion += 1;
        applyVersion += 1;
        settings = home = null;
        reset();
        renderReview();
        if (isOpen()) await load();
      }

      function init() {
        if (initialized) return controller;
        const panel = el('climate-lab-panel');
        if (!panel) return controller;
        initialized = true;
        listen(el('climate-adjust-rain'), 'input', sync);
        listen(el('climate-adjust-temperature'), 'input', sync);
        listen(el('climate-adjust-seasons'), 'change', pickSeasons);
        listen(el('climate-adjust-strength'), 'input', slideSeasons);
        listen(el('climate-adjust-disc-warm'), 'change', sync);
        listen(el('climate-adjust-disc-band'), 'change', sync);
        listen(el('climate-adjust-disc-cold'), 'change', sync);
        for (const key of ['warm', 'band', 'cold']) listen(el(`climate-adjust-disc-${key}-km`), 'input', sync);
        listen(el('btn-climate-adjust-reset'), 'click', reset);
        listen(el('btn-climate-adjust-region'), 'click', describeRegion);
        // The readouts and notes are said in the language of the moment.
        listen(doc.defaultView, 'atlas:interface-language-changed', sync);
        sync();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        settingsVersion += 1;
        applyVersion += 1;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init, dispose, open, load, apply, reset, worldChanged,
        changes, review: () => (review ? { ...review } : null),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
