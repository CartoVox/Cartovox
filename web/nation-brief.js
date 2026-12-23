/* CartoVox realm roster (nation_brief.json): realms, homelands, language intent, ground checks. */
(function attachAtlasNationBrief(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNationBrief = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function nationBriefModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    const STORE = 'cartovox.nationBrief';
    /* As many realms as a roster holds (world/nation_brief.MAX_REALMS). */
    const MAX_REALMS = 40;
    /* How a realm claims ground (world/nation_brief.REALM_POWERS), as
       [default, low, high]: the Nations panel's sliders, set here before
       there is a world to preview them on. */
    const POWER_RANGES = Object.freeze({
      strength: [1, 0.25, 4], naval_reach: [1, 0, 4], natural_borders: [1, 0.25, 4],
    });
    const POWER_KEYS = Object.freeze(Object.keys(POWER_RANGES));
    const POWER_STEP = 0.25;
    const POWER_TEXT = Object.freeze({
      strength: ['Strength', 'How much ground it claims against its neighbours: at 2 its writ runs twice as far.'],
      naval_reach: ['Naval reach', 'How far across the sea it claims islands and coasts. At 0 it claims nothing overseas.'],
      natural_borders: ['Natural borders', 'How firmly high mountains, great rivers and deserts stop it. Above 1 it stops at them.'],
    });
    const NUMERIC_FIELDS = new Set(['lat', 'lon', 'radius_km', ...POWER_KEYS]);
    const translate = key => (typeof globalThis !== 'undefined'
      && globalThis.AtlasInterfaceLanguage?.t?.(key)) || key;
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\|[a-z][a-z0-9-]*$/, '').replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    function openDisc() {
      const disc = globalThis.AtlasContinentMaps?.instance?.disc?.() || null;
      return disc && Number(disc.globe_radius_km) > 0 ? disc : null;
    }
    function flatSheet() {
      return globalThis.AtlasMapGeometry?.flatSheet?.() || null;
    }
    function discKm(point) {
      const disc = openDisc(); if (!disc || !point) return null;
      const lat = Number(point.lat), lon = Number(point.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
      const plane = globalThis.AtlasContinentMaps?.discPlane;
      if (plane?.reading) {
        const at = plane.reading(disc, lat, lon);
        return { distance: at.distance_km, bearing: Math.round(at.bearing_deg) % 360 };
      }
      const back = disc.face === 'back';
      const arc = back ? 90 + lat : 90 - lat;
      const rho = 2 * Number(disc.globe_radius_km) * Math.sin(arc * Math.PI / 360);
      const turn = lon * Math.PI / 180;
      const x = back ? -rho * Math.sin(turn) : rho * Math.sin(turn);
      const y = back ? -rho * Math.cos(turn) : -rho * Math.cos(turn);
      return { distance: Math.hypot(x, y), bearing: Math.round((Math.atan2(x, y) * 180 / Math.PI + 360) % 360) % 360 };
    }
    function discLatLon(distance, bearing) {
      const disc = openDisc(); if (!disc) return null;
      const turn = Number(bearing) * Math.PI / 180, far = Math.max(0, Number(distance));
      const x = far * Math.sin(turn), y = far * Math.cos(turn);
      const plane = globalThis.AtlasContinentMaps?.discPlane;
      if (plane?.inverse) return plane.inverse(disc, x, y);
      const back = disc.face === 'back', rho = Math.hypot(x, y);
      const arc = 2 * Math.asin(Math.min(1, rho / (2 * Number(disc.globe_radius_km))));
      return { lat: back ? arc * 180 / Math.PI - 90 : 90 - arc * 180 / Math.PI,
        lon: Math.atan2(back ? -x : x, back ? y : -y) * 180 / Math.PI };
    }
    function shownHomeland(realm) {
      if (!Number.isFinite(realm.lat) || !Number.isFinite(realm.lon)) return { first: '', second: '' };
      const disc = openDisc();
      if (disc) {
        const at = discKm(realm);
        return at ? { first: String(Math.round(at.distance)), second: String(at.bearing) } : { first: '', second: '' };
      }
      const sheet = flatSheet();
      if (sheet) {
        const at = globalThis.AtlasMapGeometry?.sheetPointKm?.({ lat: realm.lat, lon: realm.lon }, sheet);
        return at ? { first: String(Math.round(at.x)), second: String(Math.round(at.y)) } : { first: '', second: '' };
      }
      return { first: realm.lat ?? '', second: realm.lon ?? '' };
    }
    const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;
    const VERDICT_WORDS = {
      satisfied: () => t('satisfied|verdict'),
      compromised: () => t('compromised|verdict'),
      impossible: () => t('impossible|verdict'),
    };

    /* A realm's claim parameter as it is sent: clamped to its range, or
       undefined at the default, which the roster does not keep. */
    function powerValue(key, value) {
      const [fallback, low, high] = POWER_RANGES[key];
      const number = Number(value);
      if (value === undefined || value === null || value === '' || !Number.isFinite(number)) return undefined;
      const clamped = Math.round(Math.min(high, Math.max(low, number)) * 100) / 100;
      return clamped === fallback ? undefined : clamped;
    }
    /* "×1.5" as the Nations panel reads it, or "none" for a realm that
       claims nothing across the sea. */
    function powerText(key, value) {
      const number = Number(value ?? POWER_RANGES[key][0]);
      if (key === 'naval_reach' && number <= 0) return translate('none');
      return `×${Number.isFinite(number) ? Number(number.toFixed(2)) : 1}`;
    }
    // Each label is said from its message, as the server's identities are
    // (world/nation_brief.py IDENTITIES).
    const identity = (id, label) => ({ id, label, i18n: { label: { key: label, values: {} } } });
    const DEFAULT_IDENTITIES = Object.freeze([
      identity('maritime', 'Maritime'),
      identity('agrarian', 'Agrarian'),
      identity('pastoral', 'Pastoral'),
      identity('mercantile', 'Mercantile'),
      identity('industrial', 'Industrial'),
      identity('magical', 'Magical'),
    ]);
    const DEFAULT_LANGUAGE_FAMILIES = Object.freeze([
      ['vahlen', 'Vahlen'], ['aeloria', 'Aeloria'], ['qadir', 'Qadir'],
      ['shen', 'Shen'], ['motu', 'Motu'], ['khorash', 'Khorash'],
      ['malay', 'Malay-inspired'], ['tagalog', 'Filipino / Tagalog-inspired'],
      ['thai', 'Thai-inspired'], ['playful', 'Playful invented'], ['eldritch', 'Eldritch invented'],
    ].map(([id, label]) => ({ id, label })));

    const AREAS = [[120, 'Nearby'], [600, 'Surrounding region'], [1500, 'Wide region']];
    function areaOptions(radius = 600) {
      const rows = AREAS.some(([value]) => value === radius) ? AREAS : [...AREAS, [radius, `Custom area (${Number(radius)} km)`]];
      return rows.map(([value, label]) => `<option value="${Number(value)}" ${value === radius ? 'selected' : ''}>${label}</option>`).join('');
    }
    function homelandPoint(x, y) {
      if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || x > 1000 || y < 0 || y > 500) return null;
      return { lon: Math.round((x / 1000 * 360 - 180) * 100) / 100,
        lat: Math.round((90 - y / 500 * 180) * 100) / 100 };
    }
    function homelandRing(lat, lon, distance, radius) {
      const phi = lat * Math.PI / 180, lambda = lon * Math.PI / 180;
      const delta = Math.min(Math.PI, distance / radius);
      let path = '', previous = null;
      for (let i = 0; i <= 180; i++) {
        const bearing = i * 2 * Math.PI / 180;
        const p = Math.asin(Math.max(-1, Math.min(1, Math.sin(phi) * Math.cos(delta)
          + Math.cos(phi) * Math.sin(delta) * Math.cos(bearing))));
        const l = lambda + Math.atan2(Math.sin(bearing) * Math.sin(delta) * Math.cos(phi),
          Math.cos(delta) - Math.sin(phi) * Math.sin(p));
        const x = (((l * 180 / Math.PI + 180) % 360 + 360) % 360) / 360 * 1000;
        const y = (90 - p * 180 / Math.PI) / 180 * 500;
        path += `${previous === null || Math.abs(x - previous) > 500 ? 'M' : 'L'}${x.toFixed(2)},${y.toFixed(2)} `;
        previous = x;
      }
      return path;
    }

    function copyRows(rows) {
      return Array.isArray(rows) ? JSON.parse(JSON.stringify(rows)) : [];
    }

    // A row's browser-only key (create-remembered.js); never sent.
    function rowKey() {
      return `realm-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const storage = context.storage || {
        getItem: () => null,
        setItem: () => {},
      };
      const escapeHtml = context.escapeHtml || (value => String(value));
      const roster = {
        realms: [],
        identities: copyRows(DEFAULT_IDENTITIES),
        languageFamilies: copyRows(DEFAULT_LANGUAGE_FAMILIES),
      };
      const ownedListeners = [];
      let initialized = false;
      let vocabularyVersion = 0;
      let checkVersion = 0;
      let pin = null;
      let governmentCatalog = null;
      let catalogVersion = 0;
      /* The roster read from a recipe or a saved world, but its realms: kept
         as it came, so the editor sends back what it did not edit. */
      let rosterDocument = {};
      let catalogError = '';
      const governmentViews = new WeakMap();

      function governmentInput(value) {
        if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
        const ordered = field => {
          const selected = copyRows(value[field]);
          const known = governmentCatalog?.[field] || [];
          return known.map(row => row.id).filter(key => selected.includes(key))
            .concat(selected.filter(key => !known.some(row => row.id === key)));
        };
        const result = { schema_version: value.schema_version ?? 1,
          origin: value.origin || '', origin_story: String(value.origin_story || '').trim(),
          values: ordered('values'), pillars: ordered('pillars'), authority: value.authority || '' };
        return result.origin || result.origin_story || result.values.length || result.pillars.length || result.authority ? result : null;
      }

      function governmentView(realm) {
        if (!governmentViews.has(realm)) governmentViews.set(realm, { open: false, stamp: '', token: 0, html: '', timer: null });
        return governmentViews.get(realm);
      }

      function governmentOptions(rows, selected) {
        const known = (rows || []).map(row => `<option value="${escapeHtml(row.id)}" ${selected === row.id ? 'selected' : ''} title="${escapeHtml(row.description)}">${escapeHtml(row.label)}</option>`).join('');
        return `<option value="" data-i18n="Let CartoVox choose">Let CartoVox choose</option>${known}`
          + (selected && !(rows || []).some(row => row.id === selected) ? `<option selected value="${escapeHtml(selected)}">${escapeHtml(t('{choice} (saved choice)', { choice: selected }))}</option>` : '');
      }

      function governmentChecks(field, rows, selected = []) {
        const limit = governmentCatalog?.limits?.[field] || (field === 'values' ? 4 : 3);
        return `<fieldset class="nation-government-choices"><legend>${escapeHtml(field === 'values' ? t('Values') : t('Societal pillars'))} <small>${escapeHtml(t('Choose up to {count}', { count: limit }))}</small></legend>${(rows || []).map(row => `<label title="${escapeHtml(row.description)}"><input type="checkbox" data-government-field="${field}" value="${escapeHtml(row.id)}" ${selected.includes(row.id) ? 'checked' : ''} ${selected.length >= limit && !selected.includes(row.id) ? 'disabled' : ''}><span>${escapeHtml(row.label)}</span></label>`).join('')}</fieldset>`;
      }

      function governmentEditor(realm) {
        const input = governmentInput(realm.government) || {};
        const view = governmentView(realm);
        return `<details class="nation-government" ${view.open || realm.government_error ? 'open' : ''}>
          <summary data-i18n="Government">Government <span class="side-note">${escapeHtml(realm.government_error ? t('Saved choices need attention') : input.origin || input.authority || input.values?.length || input.pillars?.length || input.origin_story ? t('Your choices') : t('Optional'))}</span></summary>
          ${realm.government_error ? `<p class="cell-error" data-government-error role="alert">${escapeHtml(t('Saved government choices could not be read: {reason} Select new choices or clear this notice.', { reason: realm.government_error }))}</p>` : ''}
          <p class="nation-government-help" data-i18n="Describe how this society began, what it values, and who holds power. These are your worldbuilding choices; they do not predict a society from its language or land.">Describe how this society began, what it values, and who holds power. These are your worldbuilding choices; they do not predict a society from its language or land.</p>
          ${governmentCatalog ? `<div class="nation-government-grid">
            <label data-i18n="Origin">Origin<select data-government-field="origin" aria-label="Government origin" data-i18n-attrs="aria-label">${governmentOptions(governmentCatalog.origins, input.origin)}</select></label>
            <label data-i18n="Authority">Authority<select data-government-field="authority" aria-label="Government authority" data-i18n-attrs="aria-label">${governmentOptions(governmentCatalog.authorities, input.authority)}</select></label>
          </div>
          <label class="nation-government-story" data-i18n="Origin story (optional)">Origin story (optional)<textarea data-government-field="origin_story" aria-label="Government origin story" maxlength="${governmentCatalog.limits.origin_story}" rows="3" placeholder="Tell the founders’ story in your own words…" data-i18n-attrs="aria-label placeholder">${escapeHtml(realm.government?.origin_story || '')}</textarea><small>${escapeHtml(t('Up to {count} characters. Add detail to an origin, or choose Author’s origin.', { count: governmentCatalog.limits.origin_story }))}</small></label>
          <div class="nation-government-grid">${governmentChecks('values', governmentCatalog.values, input.values)}${governmentChecks('pillars', governmentCatalog.pillars, input.pillars)}</div>` : `<p class="nation-government-help">${escapeHtml(catalogError || t('Loading government choices…'))}</p>${catalogError ? '<button type="button" class="text-btn" data-government-retry data-i18n="Retry government choices">Retry government choices</button>' : ''}`}
          <div class="nation-government-preview" data-government-preview aria-live="polite">${view.html || '<p class="nation-government-help" data-i18n="Leave these choices empty to use the existing government generator. With choices, authority is inferred unless you select it.">Leave these choices empty to use the existing government generator. With choices, authority is inferred unless you select it.</p>'}</div>
          <button type="button" class="text-btn" data-government-clear data-i18n="Clear government choices">Clear government choices</button>
        </details>`;
      }

      function publishGovernment(realm) {
        const index = roster.realms.indexOf(realm);
        const host = index >= 0 ? doc.querySelector?.(`[data-realm-index="${index}"] [data-government-preview]`) : null;
        if (host) host.innerHTML = governmentView(realm).html;
      }

      function previewGovernment(realm, delay = 0) {
        const input = governmentInput(realm.government);
        const view = governmentView(realm);
        const stamp = JSON.stringify({ input, error: realm.government_error || '' });
        if (view.stamp === stamp) return;
        view.stamp = stamp;
        const token = ++view.token;
        clearTimeout(view.timer);
        view.html = input ? '<p class="side-note" data-i18n="Reading your government choices…">Reading your government choices…</p>' : realm.government_error ? '<p class="nation-government-help" data-i18n="The unreadable saved design is not applied. Choose new fields to describe a government, or clear to use the existing generator.">The unreadable saved design is not applied. Choose new fields to describe a government, or clear to use the existing generator.</p>' : '<p class="nation-government-help" data-i18n="Leave these choices empty to use the existing government generator. With choices, authority is inferred unless you select it.">Leave these choices empty to use the existing government generator. With choices, authority is inferred unless you select it.</p>';
        publishGovernment(realm);
        if (!input) return;
        view.timer = setTimeout(async () => {
          try {
            const response = await request('/api/government/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ government: input }) });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || t('Could not read government choices.'));
            if (!initialized || !roster.realms.includes(realm) || token !== view.token) return;
            // The composed name in the reader's language (world/ui_text.py sidecars).
            const result = globalThis.AtlasInterfaceLanguage?.sayAll?.(data.government) ?? data.government;
            view.html = result ? `<strong>${escapeHtml(result.government_type)}</strong><p>${escapeHtml(result.government_desc)}</p><small>${escapeHtml(result.ruler_title)} · ${escapeHtml(result.authority_source === 'chosen' ? t('Authority chosen by you. Authored worldbuilding.') : t('Authority inferred from your choices. Authored worldbuilding.'))}</small>${(result.warnings || []).map(warning => `<p class="nation-government-help">${escapeHtml(warning)}</p>`).join('')}` : '';
          } catch (error) {
            if (!initialized || !roster.realms.includes(realm) || token !== view.token) return;
            view.html = `<p class="cell-error">${escapeHtml(error.message)}</p><button type="button" class="text-btn" data-government-preview-retry data-i18n="Retry government preview">Retry government preview</button>`;
          }
          publishGovernment(realm);
        }, delay);
      }

      async function loadGovernmentCatalog() {
        const version = ++catalogVersion;
        catalogError = '';
        try {
          const response = await request('/api/government/catalog');
          const data = await response.json();
          if (!response.ok || !Array.isArray(data.government?.origins)) throw new Error(data.error || t('Government choices could not be loaded. Your saved choices are retained.'));
          if (!initialized || version !== catalogVersion) return;
          governmentCatalog = data.government;
        } catch (error) {
          if (!initialized || version !== catalogVersion) return;
          catalogError = error.message;
        }
        render();
      }

      function updateGovernment(target) {
        const field = target?.dataset?.governmentField;
        if (!['origin', 'origin_story', 'values', 'pillars', 'authority'].includes(field)) return false;
        const row = target.closest?.('[data-realm-index]');
        const realm = roster.realms[Number(row?.dataset.realmIndex)];
        if (!realm) return false;
        const input = governmentInput(realm.government) || { schema_version: 1, origin: '', origin_story: '', values: [], pillars: [], authority: '' };
        if (['values', 'pillars'].includes(field)) {
          const selections = new Set(input[field]);
          if (target.checked) selections.add(target.value); else selections.delete(target.value);
          const limit = governmentCatalog?.limits?.[field] || (field === 'values' ? 4 : 3);
          if (selections.size > limit) { target.checked = false; return true; }
          input[field] = [...selections];
          row?.querySelectorAll?.(`input[data-government-field="${field}"]`).forEach(box => { box.disabled = input[field].length >= limit && !box.checked; });
        } else input[field] = target.value;
        realm.government = input;
        delete realm.government_error;
        touch(realm, 'government', 'government_error');
        edited(realm);
        row?.querySelector?.('[data-government-error]')?.remove?.();
        const summary = row?.querySelector?.('.nation-government > summary .side-note');
        if (summary) summary.textContent = governmentInput(input) ? t('Your choices') : t('Optional');
        governmentView(realm).open = true;
        invalidateCheck(); save();
        previewGovernment(realm, field === 'origin_story' ? 250 : 0);
        return true;
      }

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function read() {
        try {
          const saved = JSON.parse(storage.getItem(STORE) || '{}');
          rosterDocument = saved.document && typeof saved.document === 'object'
            && !Array.isArray(saved.document) ? saved.document : {};
          return copyRows(saved.realms).map(row => (row && typeof row === 'object'
            && !row.key ? { ...row, key: rowKey() } : row));
        } catch (error) {
          return [];
        }
      }

      function save() {
        try {
          storage.setItem(STORE, JSON.stringify(Object.keys(rosterDocument).length
            ? { realms: roster.realms, document: rosterDocument } : { realms: roster.realms }));
        } catch (error) { /* private mode retains the in-memory roster */ }
        context.onRosterChange?.();
      }

      // Changed in this session: no longer a remembered realm.
      function edited(realm) {
        if (!realm?.key) return;
        context.onEdited?.(realm.key);
        const index = roster.realms.indexOf(realm);
        if (index >= 0) doc.querySelector?.(`[data-realm-index="${index}"] .nation-earlier-tag`)?.remove?.();
      }

      /* A realm read from a saved roster carries the record it was read
         from (``kept``) and the fields the editor has changed since
         (``edited``). Everything else in the record -- its colour, its
         traced border, whether it was added to a built world, fields a
         later version adds -- goes back exactly as it came. */
      function touch(realm, ...keys) {
        if (!realm?.kept) return;
        realm.edited = [...new Set([...(realm.edited || []), ...keys])];
      }

      const FIELD_KEYS = Object.freeze({ lat: 'homeland', lon: 'homeland', radius_km: 'homeland' });

      function payload() {
        const realms = roster.realms
          .filter(realm => (realm.name || '').trim())
          .map((realm) => {
            const result = {
              name: realm.name,
              capital: realm.capital || '',
              identity: realm.identity || '',
              language_family: realm.language_family || '',
              language_family_mode: realm.language_family
                ? (realm.language_family_mode || 'prefer') : '',
            };
            if (realm.id) result.id = realm.id;
            POWER_KEYS.forEach((key) => {
              const value = powerValue(key, realm[key]);
              if (value !== undefined) result[key] = value;
            });
            const government = governmentInput(realm.government);
            if (government) result.government = government;
            if (Number.isFinite(realm.lat) && Number.isFinite(realm.lon)) {
              result.homeland = { lat: realm.lat, lon: realm.lon };
              if (Number.isFinite(realm.radius_km)) {
                result.homeland.radius_km = realm.radius_km;
              }
            }
            if (!realm.kept || typeof realm.kept !== 'object') return result;
            const kept = JSON.parse(JSON.stringify(realm.kept));
            (realm.edited || []).forEach((key) => {
              if (key === 'homeland' && result.homeland && kept.homeland
                  && typeof kept.homeland === 'object') {
                // The pin's point and reach; anything else the homeland says stays.
                kept.homeland = { ...kept.homeland, ...result.homeland };
              } else if (key in result) kept[key] = result[key];
              else delete kept[key];
            });
            return kept;
          });
        return realms.length ? { ...rosterDocument, realms } : null;
      }

      function render() {
        const host = doc.getElementById?.('nation-brief-realms');
        const count = doc.getElementById?.('nation-brief-count');
        if (!host) return;
        host.querySelectorAll?.('[data-realm-index]').forEach(row => {
          const realm = roster.realms[Number(row.dataset.realmIndex)];
          if (realm) governmentView(realm).open = !!row.querySelector('.nation-government')?.open;
        });
        if (count) {
          const named = roster.realms.filter(
            realm => (realm.name || '').trim()).length;
          count.textContent = named ? (named === 1 ? t('1 realm') : t('{count} realms', { count: named })) : t('none yet');
        }
        const disc = openDisc();
        const sheet = disc ? null : flatSheet();
        host.innerHTML = roster.realms.map((realm, index) => {
          const shown = shownHomeland(realm);
          return `
          <div class="nation-realm" data-realm-index="${index}">
            ${context.isEarlier?.(realm.key) ? '<p class="nation-earlier-tag" data-i18n="Named in an earlier session">Named in an earlier session</p>' : ''}
            <div class="nation-realm-row">
              <input data-realm-field="name" placeholder="Realm name"
                     value="${escapeHtml(realm.name || '')}" maxlength="120" data-i18n-attrs="placeholder">
              <input data-realm-field="capital" placeholder="Capital"
                     value="${escapeHtml(realm.capital || '')}" maxlength="120" data-i18n-attrs="placeholder">
              <button type="button" class="icon-btn" data-realm-remove
                      aria-label="Remove this realm" data-i18n-attrs="aria-label">×</button>
            </div>
            <div class="nation-realm-row">
              <select data-realm-field="identity" aria-label="Realm identity" data-i18n-attrs="aria-label">
                <option value="" data-i18n="No particular identity">No particular identity</option>
                ${roster.identities.map(row => `
                  <option value="${escapeHtml(row.id)}"
                    ${realm.identity === row.id ? 'selected' : ''}
                    title="${escapeHtml(say(row.i18n?.needs, row.needs || ''))}">${escapeHtml(say(row.i18n?.label, row.label))}</option>`).join('')}
              </select>
            </div>
            <div class="nation-homeland">
              <strong data-i18n="Homeland">Homeland</strong>
              <span class="nation-homeland-status" data-homeland-summary>${escapeHtml(Number.isFinite(realm.lat) && Number.isFinite(realm.lon) ? t('Pinned on the map') : t('Not pinned — let CartoVox choose a starting place'))}</span>
              <button type="button" class="btn btn-ghost btn-sm" data-realm-pin>${escapeHtml(Number.isFinite(realm.lat) && Number.isFinite(realm.lon) ? t('Move homeland pin') : t('Pin homeland on map'))}</button>
              <button type="button" class="text-btn ${Number.isFinite(realm.lat) && Number.isFinite(realm.lon) ? '' : 'hidden'}" data-realm-unpin data-i18n="Let CartoVox choose instead">Let CartoVox choose instead</button>
              <label data-i18n="Where to look around the pin">Where to look around the pin
                <select data-realm-field="radius_km" aria-label="Homeland search area" data-i18n-attrs="aria-label">${areaOptions(realm.radius_km)}</select>
              </label>
              <small data-i18n="CartoVox looks here for a suitable starting place. This does not set the realm’s final borders.">CartoVox looks here for a suitable starting place. This does not set the realm’s final borders.</small>
              <details class="nation-coordinates"><summary data-i18n="Exact coordinates (optional)">Exact coordinates (optional)</summary>
                <label data-i18n="${disc ? 'Distance from the hub in km' : sheet ? 'East (km)' : 'Latitude — north or south'}">${escapeHtml(t(disc ? 'Distance from the hub in km' : sheet ? 'East (km)' : 'Latitude — north or south'))} <input data-realm-field="lat" type="number" step="0.001" min="${disc ? 0 : sheet ? -sheet.width_km / 2 : -90}" max="${disc ? Number(disc.rim_km) || 90 : sheet ? sheet.width_km / 2 : 90}" aria-label="${escapeHtml(t(disc ? 'Distance from the hub in km' : sheet ? 'East (km)' : 'Homeland latitude'))}" value="${shown.first}" data-i18n-attrs="aria-label"></label>
                <small data-i18n="${disc ? '0 is the hub; the rim is as far as a homeland can sit.' : sheet ? '0 is the middle; positive numbers go east, negative numbers go west.' : '0 is the equator; positive numbers go north, negative numbers go south.'}">${escapeHtml(t(disc ? '0 is the hub; the rim is as far as a homeland can sit.' : sheet ? '0 is the middle; positive numbers go east, negative numbers go west.' : '0 is the equator; positive numbers go north, negative numbers go south.'))}</small>
                <label data-i18n="${disc ? 'Bearing (0–359°)' : sheet ? 'North (km)' : 'Longitude — east or west'}">${escapeHtml(t(disc ? 'Bearing (0–359°)' : sheet ? 'North (km)' : 'Longitude — east or west'))} <input data-realm-field="lon" type="number" step="0.001" min="${disc ? 0 : sheet ? -sheet.height_km / 2 : -180}" max="${disc ? 359 : sheet ? sheet.height_km / 2 : 180}" aria-label="${escapeHtml(t(disc ? 'Bearing (0–359°)' : sheet ? 'North (km)' : 'Homeland longitude'))}" value="${shown.second}" data-i18n-attrs="aria-label"></label>
                <small data-i18n="${disc ? '0 is toward the top of the map; bearings run clockwise.' : sheet ? '0 is the middle; positive numbers go north, negative numbers go south.' : '0 is the map’s centre; positive numbers go east, negative numbers go west.'}">${escapeHtml(t(disc ? '0 is toward the top of the map; bearings run clockwise.' : sheet ? '0 is the middle; positive numbers go north, negative numbers go south.' : '0 is the map’s centre; positive numbers go east, negative numbers go west.'))}</small>
                <label data-i18n="Distance from pin (kilometres)">Distance from pin (kilometres) <input data-realm-field="radius_km" type="number" step="0.001" min="120" max="3000" aria-label="Homeland radius in kilometres" value="${realm.radius_km ?? 600}" data-i18n-attrs="aria-label"></label>
              </details>
            </div>
            <div class="nation-realm-row">
              <select data-realm-field="language_family"
                      aria-label="Realm language family"
                      title="Language family for this realm" data-i18n-attrs="aria-label title">
                <option value="" data-i18n="Use World Brief and geography">Use World Brief and geography</option>
                ${familyOptions(realm.language_family)}
              </select>
              <select data-realm-field="language_family_mode"
                      aria-label="Language family strength"
                      title="Prefer may yield to geographic sharing; Lock is exact"
                      ${realm.language_family ? '' : 'disabled'} data-i18n-attrs="aria-label title">
                <option value="prefer"
                  ${(realm.language_family_mode || 'prefer') === 'prefer' ? 'selected' : ''} data-i18n="Prefer family">Prefer family</option>
                <option value="lock"
                  ${realm.language_family_mode === 'lock' ? 'selected' : ''} data-i18n="Lock family">Lock family</option>
              </select>
            </div>
            ${powersEditor(realm, index)}
            ${governmentEditor(realm)}
          </div>`;
        }).join('') || '<p class="side-note" data-i18n="No realms yet.">No realms yet.</p>';
        roster.realms.forEach(realm => previewGovernment(realm));
      }

      /* Strength, naval reach and natural borders: the Nations panel's
         three sliders, with the same ranges and help. There is no world to
         preview them on yet, so each says what it does instead. */
      function powersEditor(realm, index) {
        const sliders = POWER_KEYS.map((key) => {
          const [fallback, low, high] = POWER_RANGES[key];
          const [label, note] = POWER_TEXT[key];
          const value = powerValue(key, realm[key]) ?? fallback;
          const id = `nation-power-${index}-${key}`;
          return `<div class="nation-power">
                <label for="${id}"><span data-i18n="${escapeHtml(label)}">${escapeHtml(label)}</span>
                  <output for="${id}" data-power-output>${escapeHtml(powerText(key, value))}</output></label>
                <input id="${id}" type="range" min="${low}" max="${high}" step="${POWER_STEP}" value="${value}" data-realm-field="${key}">
                <small data-i18n="${escapeHtml(note)}">${escapeHtml(note)}</small>
              </div>`;
        }).join('');
        return `<div class="nation-powers" role="group" aria-label="How it claims ground" data-i18n-attrs="aria-label">
              <strong data-i18n="How it claims ground">How it claims ground</strong>
              ${sliders}
            </div>`;
      }

      /* The installed families, then the author's own tongues from the
         World Brief on the same sheet (or the saved world's). */
      function tongueRows() {
        const fromBrief = (state.activeBrief?.naming?.tongues || [])
          .filter(row => row && row.id)
          .map(row => ({ id: `tongue:${row.id}`, label: row.name || row.id,
            description: 'A tongue you defined', custom: true }));
        const known = new Set(fromBrief.map(row => row.id));
        const fromWorld = roster.languageFamilies.filter(row => row.custom && !known.has(row.id));
        return fromBrief.concat(fromWorld);
      }

      function familyOptions(selected) {
        const option = row => `
                  <option value="${escapeHtml(row.id)}"
                    ${selected === row.id ? 'selected' : ''}
                    title="${escapeHtml(row.description || '')}">${escapeHtml(row.label)}</option>`;
        const installed = roster.languageFamilies.filter(row => !row.custom).map(option).join('');
        const own = tongueRows().map(option).join('');
        return own
          ? `<optgroup label="Your tongues">${own}</optgroup><optgroup label="Installed families">${installed}</optgroup>`
          : installed;
      }

      function renderVerdicts(report) {
        const host = doc.getElementById?.('nation-brief-verdicts');
        if (!host) return;
        if (!report) {
          host.innerHTML = '';
          return;
        }
        const rows = [
          ...(report.realms || []).flatMap(realm =>
            (realm.findings || []).map(finding => ({
              ...finding, realm: realm.realm,
            }))),
          ...(report.brief_findings || []),
        ];
        if (!rows.length) {
          host.innerHTML = '<p class="side-note" data-i18n="Nothing to check yet.">Nothing to check yet.</p>';
          return;
        }
        const order = { impossible: 0, compromised: 1, satisfied: 2 };
        rows.sort((first, second) =>
          (order[first.verdict] ?? 3) - (order[second.verdict] ?? 3));
        // A finding is said from the message saved beside its English.
        const said = (row, field) => say(row.i18n?.[field], row[field]);
        host.innerHTML = rows.map(row => `
          <div class="verdict verdict-${escapeHtml(row.verdict)}">
            <span class="verdict-tag">${escapeHtml(VERDICT_WORDS[row.verdict]?.() ?? row.verdict)}</span>
            <span>${row.realm ? `<strong>${escapeHtml(row.realm)}</strong> — ` : ''}
              ${escapeHtml(said(row, 'detail'))}
              ${row.remedy
                ? `<em class="verdict-remedy">${escapeHtml(said(row, 'remedy'))}</em>`
                : ''}
            </span>
          </div>`).join('');
      }

      function updateField(target) {
        const field = target?.dataset?.realmField;
        if (!field) return false;
        const index = Number(
          target.closest?.('[data-realm-index]')?.dataset.realmIndex);
        if (!Number.isInteger(index) || !roster.realms[index]) return false;
        const value = target.value;
        if ((field === 'lat' || field === 'lon') && (openDisc() || flatSheet())) {
          const row = target.closest?.('[data-realm-index]');
          const first = row?.querySelector?.('[data-realm-field="lat"]')?.value ?? '';
          const second = row?.querySelector?.('[data-realm-field="lon"]')?.value ?? '';
          if (first === '' || second === '') {
            roster.realms[index].lat = undefined;
            roster.realms[index].lon = undefined;
          } else {
            const a = Number(first), b = Number(second);
            const point = openDisc() ? discLatLon(a, b)
              : (() => {
                const sheet = flatSheet();
                return sheet ? {
                  lon: (a + sheet.width_km / 2) / sheet.width_km * 360 - 180,
                  lat: b / (sheet.height_km / 2) * 90,
                } : null;
              })();
            roster.realms[index].lat = point && Number.isFinite(a) && Number.isFinite(b) ? point.lat : undefined;
            roster.realms[index].lon = point && Number.isFinite(a) && Number.isFinite(b) ? point.lon : undefined;
          }
        } else {
          roster.realms[index][field] = NUMERIC_FIELDS.has(field)
            ? (value === '' ? undefined : Number(value))
            : value;
        }
        touch(roster.realms[index], FIELD_KEYS[field] || field);
        edited(roster.realms[index]);
        if (field === 'language_family') touch(roster.realms[index], 'language_family_mode');
        if (field === 'language_family' && !value) {
          roster.realms[index].language_family_mode = 'prefer';
        }
        if (POWER_KEYS.includes(field)) {
          const output = target.closest?.('.nation-power')?.querySelector?.('[data-power-output]');
          if (output) output.textContent = powerText(field, roster.realms[index][field]);
        } else if (NUMERIC_FIELDS.has(field)) {
          const realm = roster.realms[index];
          const row = target.closest?.('[data-realm-index]');
          const chosen = Number.isFinite(realm.lat) && Number.isFinite(realm.lon);
          const summary = row?.querySelector?.('[data-homeland-summary]');
          if (summary) summary.textContent = chosen ? t('Pinned on the map') : t('Not pinned — let CartoVox choose a starting place');
          const button = row?.querySelector?.('[data-realm-pin]');
          if (button) button.textContent = chosen ? t('Move homeland pin') : t('Pin homeland on map');
          row?.querySelector?.('[data-realm-unpin]')?.classList.toggle('hidden', !chosen);
          if (field === 'radius_km') {
            const select = row?.querySelector?.('select[data-realm-field="radius_km"]');
            if (select && select !== target) select.innerHTML = areaOptions(realm.radius_km);
          }
        }
        invalidateCheck();
        save();
        return true;
      }

      function invalidateCheck() {
        checkVersion += 1;
        renderVerdicts(null);
      }

      function updateCount() {
        const count = doc.getElementById?.('nation-brief-count');
        if (!count) return;
        const named = roster.realms.filter(
          realm => (realm.name || '').trim()).length;
        count.textContent = named ? (named === 1 ? t('1 realm') : t('{count} realms', { count: named })) : t('none yet');
      }

      function addRealm() {
        roster.realms.push({
          key: rowKey(), name: '', capital: '', identity: '', language_family: '',
          language_family_mode: 'prefer',
        });
        invalidateCheck();
        save();
        render();
      }

      function clear() {
        roster.realms = [];
        rosterDocument = {};
        invalidateCheck();
        save();
        render();
        return true;
      }

      function named() {
        return roster.realms.filter(realm => String(realm.name || '').trim())
          .map(realm => ({ key: realm.key, name: String(realm.name).trim(),
            capital: String(realm.capital || '').trim() }));
      }

      // Chosen by name from Create's remembered list, so it does not ask.
      function removeKeys(keys) {
        const gone = new Set(keys || []);
        const before = roster.realms.length;
        roster.realms = roster.realms.filter(realm => !gone.has(realm.key));
        if (roster.realms.length === before) return 0;
        if (!roster.realms.length) rosterDocument = {};
        invalidateCheck();
        save();
        if (initialized) render();
        return before - roster.realms.length;
      }

      function reload() {
        roster.realms = read();
        invalidateCheck();
        if (initialized) render();
        context.onRosterChange?.();
        return roster.realms.length;
      }

      /* A normalised realm roster (from a world recipe or a saved world)
         back into editor rows. Unreadable realms are dropped one at a time. */
      function replace(document) {
        const rows = Array.isArray(document?.realms) ? document.realms : [];
        const { realms: _realms, ...rest } = document && typeof document === 'object'
          && !Array.isArray(document) ? document : {};
        // ``realms`` holds its place among the document's keys.
        rosterDocument = Object.keys(rest).length
          ? JSON.parse(JSON.stringify({ ...document, realms: null })) : {};
        roster.realms = rows
          .filter(realm => realm && typeof realm === 'object'
            && String(realm.name || '').trim())
          .slice(0, MAX_REALMS)
          .map((realm) => {
            const row = {
              key: rowKey(),
              name: String(realm.name || ''),
              capital: String(realm.capital || ''),
              identity: String(realm.identity || ''),
              language_family: String(realm.language_family || ''),
              language_family_mode: String(realm.language_family_mode || 'prefer'),
            };
            if (realm.id) row.id = String(realm.id);
            POWER_KEYS.forEach((key) => {
              const value = powerValue(key, realm[key]);
              if (value !== undefined) row[key] = value;
            });
            const government = governmentInput(realm.government);
            if (government) row.government = government;
            if (typeof realm.government_error === 'string' && realm.government_error) {
              row.government_error = realm.government_error;
            }
            row.kept = JSON.parse(JSON.stringify(realm));
            // A value beyond the sliders' range is sent as they show it.
            row.edited = POWER_KEYS.filter(key => powerValue(key, realm[key]) !== undefined
              && powerValue(key, realm[key]) !== realm[key]);
            const home = realm.homeland;
            if (home && Number.isFinite(Number(home.lat))
                && Number.isFinite(Number(home.lon))) {
              row.lat = Number(home.lat);
              row.lon = Number(home.lon);
              if (Number.isFinite(Number(home.radius_km))) {
                row.radius_km = Number(home.radius_km);
              }
            }
            return row;
          });
        invalidateCheck();
        save();
        if (initialized) render();
        return roster.realms.length;
      }

      async function check() {
        const host = doc.getElementById?.('nation-brief-verdicts');
        const candidate = payload();
        if (!candidate) {
          if (host) {
            host.innerHTML = '<p class="side-note" data-i18n="Describe a realm first.">Describe a realm first.</p>';
          }
          return null;
        }
        const worldId = state.activeWorldId;
        if (!worldId) {
          if (host) {
            host.innerHTML = `<p class="side-note">${escapeHtml(t('Open a world to check these against real ground. The roster is still carried into the next world you generate.'))}</p>`;
          }
          return null;
        }
        const version = ++checkVersion;
        if (host) {
          host.innerHTML = '<p class="side-note" data-i18n="Checking against the ground…">Checking against the ground…</p>';
        }
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/nation-brief/check`, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ brief: candidate }),
            });
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('could not check the realm roster'));
          }
          if (!initialized || version !== checkVersion
              || state.activeWorldId !== worldId
              || JSON.stringify(candidate) !== JSON.stringify(payload())) {
            return null;
          }
          renderVerdicts(data.report);
          return data.report;
        } catch (error) {
          if (host && initialized && version === checkVersion
              && state.activeWorldId === worldId) {
            host.innerHTML = `<p class="cell-error">${escapeHtml(error.message)}</p>`;
          }
          return null;
        }
      }

      async function refresh(worldId = state.activeWorldId) {
        const version = ++vocabularyVersion;
        invalidateCheck();
        roster.identities = copyRows(DEFAULT_IDENTITIES);
        roster.languageFamilies = copyRows(DEFAULT_LANGUAGE_FAMILIES);
        render();
        if (!worldId) {
          return null;
        }
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/nation-brief`);
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || t('could not load the realm roster'));
          }
          if (!initialized || version !== vocabularyVersion
              || state.activeWorldId !== worldId) return null;
          roster.identities = copyRows(data.identities?.length
            ? data.identities : DEFAULT_IDENTITIES);
          roster.languageFamilies = copyRows(data.language_families?.length
            ? data.language_families : DEFAULT_LANGUAGE_FAMILIES);
          render();
          return data;
        } catch (error) {
          if (initialized && version === vocabularyVersion) render();
          return null;
        }
      }

      function handleInput(event) {
        if (updateGovernment(event.target)) return;
        if (updateField(event.target)) updateCount();
      }

      function handleChange(event) {
        if (updateGovernment(event.target)) return;
        if (!updateField(event.target)) return;
        if (['language_family', 'radius_km'].includes(event.target.dataset.realmField) && event.target.tagName === 'SELECT') render();
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        Helpers.confirmThen(context.requestConfirmation, options, action);
      }

      function handleClick(event) {
        if (event.target.closest?.('[data-government-retry]')) { loadGovernmentCatalog(); return; }
        if (event.target.closest?.('[data-government-clear], [data-government-preview-retry]')) {
          const realm = roster.realms[Number(event.target.closest('[data-realm-index]').dataset.realmIndex)];
          if (!realm) return;
          if (event.target.closest('[data-government-clear]')) { delete realm.government; delete realm.government_error; touch(realm, 'government', 'government_error'); edited(realm); invalidateCheck(); save(); render(); }
          else { governmentView(realm).stamp = ''; previewGovernment(realm); }
          return;
        }
        if (event.target.closest?.('[data-realm-pin]')) {
          openPin(Number(event.target.closest('[data-realm-index]').dataset.realmIndex)); return;
        }
        if (event.target.closest?.('[data-realm-unpin]')) {
          const row = roster.realms[Number(event.target.closest('[data-realm-index]').dataset.realmIndex)];
          if (row) { delete row.lat; delete row.lon; touch(row, 'homeland'); edited(row); invalidateCheck(); save(); render(); }
          return;
        }
        if (!event.target.closest?.('[data-realm-remove]')) return;
        const index = Number(
          event.target.closest?.('[data-realm-index]')?.dataset.realmIndex);
        if (!Number.isInteger(index) || !roster.realms[index]) return;
        const realm = roster.realms[index];
        confirmThen({
          eyebrow: 'Nations',
          title: realm.name ? t('Remove the realm “{name}”?', { name: realm.name }) : t('Remove the realm?'),
          description: 'Its capital, identity and everything described for it go.',
          confirmLabel: 'Remove realm',
        }, () => {
          if (roster.realms[index] !== realm) return;
          roster.realms.splice(index, 1);
          invalidateCheck();
          save();
          render();
        });
      }

      function closePin() {
        const index = pin ? roster.realms.indexOf(pin.realm) : -1;
        doc.getElementById?.('nation-pin-modal')?.classList.add('hidden');
        pin = null;
        if (index >= 0) doc.querySelector?.(`[data-realm-index="${index}"] [data-realm-pin]`)?.focus();
      }

      function renderPin() {
        if (!pin) return;
        const overlay = doc.getElementById('nation-pin-overlay');
        const chosen = Number.isFinite(pin.lat) && Number.isFinite(pin.lon);
        doc.getElementById('nation-pin-apply').disabled = !chosen;
        doc.getElementById('nation-pin-status').textContent = chosen
          ? t('Pin placed. The gold outline shows where CartoVox will look for a suitable starting place. Move it by clicking again.')
          : t('Click or tap a place on the map. You can also use the arrow keys to move a pin.');
        overlay.innerHTML = chosen ? `<path d="${homelandRing(pin.lat, pin.lon, pin.radius_km, pin.planetRadius)}" fill="none" stroke="#ffe393" stroke-width="3" vector-effect="non-scaling-stroke"/>
          <circle cx="${(pin.lon + 180) / 360 * 1000}" cy="${(90 - pin.lat) / 180 * 500}" r="7" fill="#ffe393" stroke="#16191e" stroke-width="2"/>` : '';
      }

      function openPin(index) {
        const realm = roster.realms[index];
        const modal = doc.getElementById?.('nation-pin-modal');
        if (!realm || !modal) return false;
        const map = context.homelandMap?.() || {};
        pin = { realm, worldId: state.activeWorldId, lat: realm.lat, lon: realm.lon,
          radius_km: Number.isFinite(realm.radius_km) ? realm.radius_km : 600,
          planetRadius: Number(map.radius) > 0 ? Number(map.radius) : 6371 };
        doc.getElementById('nation-pin-title').textContent = realm.name ? t('Pin homeland · {name}', { name: realm.name }) : t('Pin homeland');
        doc.getElementById('nation-pin-map-note').textContent = map.note || t('No terrain map yet. Choose an approximate position, or import or open a map first to place it on known land.');
        const image = doc.getElementById('nation-pin-image');
        image.removeAttribute('href');
        if (map.url) image.setAttribute('href', map.url);
        doc.getElementById('nation-pin-area').innerHTML = areaOptions(pin.radius_km);
        modal.classList.remove('hidden');
        renderPin();
        doc.getElementById('nation-pin-map').focus?.();
        return true;
      }

      function applyPin() {
        if (!pin || !Number.isFinite(pin.lat) || !Number.isFinite(pin.lon)) return false;
        if (!roster.realms.includes(pin.realm) || state.activeWorldId !== pin.worldId) { closePin(); return false; }
        Object.assign(pin.realm, { lat: pin.lat, lon: pin.lon, radius_km: pin.radius_km });
        touch(pin.realm, 'homeland');
        edited(pin.realm);
        invalidateCheck(); save(); render(); closePin();
        return true;
      }

      function init() {
        if (initialized) return controller;
        const host = doc.getElementById?.('nation-brief-realms');
        if (!host) return controller;
        initialized = true;
        roster.realms = read();
        if (roster.realms.length) save();
        listen(doc.getElementById?.('btn-add-realm'), 'click', addRealm);
        listen(doc.getElementById?.('btn-check-realms'), 'click', check);
        listen(host, 'input', handleInput);
        listen(host, 'change', handleChange);
        listen(host, 'click', handleClick);
        listen(doc.getElementById?.('nation-pin-close'), 'click', closePin);
        listen(doc.getElementById?.('nation-pin-cancel'), 'click', closePin);
        listen(doc.getElementById?.('nation-pin-apply'), 'click', applyPin);
        listen(doc.getElementById?.('nation-pin-image'), 'error', () => {
          if (pin) doc.getElementById('nation-pin-map-note').textContent = t('The terrain image could not be loaded. This is a blank world grid; cancel and reopen the map to retry.');
        });
        listen(doc.getElementById?.('nation-pin-area'), 'change', event => {
          if (pin) { pin.radius_km = Number(event.target.value); renderPin(); }
        });
        listen(doc.getElementById?.('nation-pin-map'), 'click', event => {
          if (!pin) return;
          const svg = event.currentTarget;
          const point = svg.createSVGPoint(); point.x = event.clientX; point.y = event.clientY;
          const matrix = svg.getScreenCTM();
          if (!matrix) return;
          const local = point.matrixTransform(matrix.inverse());
          const location = homelandPoint(local.x, local.y);
          if (location) { Object.assign(pin, location); renderPin(); }
        });
        listen(doc.getElementById?.('nation-pin-modal'), 'keydown', event => {
          if (!pin) return;
          if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closePin(); return; }
          if (event.target.id !== 'nation-pin-map' || !['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(event.key)) return;
          event.preventDefault();
          const step = event.shiftKey ? 10 : 1;
          pin.lat = Math.max(-90, Math.min(90, (pin.lat ?? 0) + (event.key === 'ArrowUp' ? step : event.key === 'ArrowDown' ? -step : 0)));
          pin.lon = Number(((((pin.lon ?? 0) + (event.key === 'ArrowRight' ? step : event.key === 'ArrowLeft' ? -step : 0) + 540) % 360) - 180).toFixed(2));
          renderPin();
        });
        render();
        request('/api/workflows').catch(() => null);
        loadGovernmentCatalog();
        refresh();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        vocabularyVersion += 1;
        catalogVersion += 1;
        roster.realms.forEach(realm => { const view = governmentView(realm); view.token += 1; clearTimeout(view.timer); view.stamp = ''; });
        checkVersion += 1;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        render,
        dispose,
        payload,
        replace,
        check,
        refresh,
        render,
        renderVerdicts,
        addRealm,
        clear,
        named,
        removeKeys,
        reload,
        openPin,
        applyPin,
        state: () => ({
          realms: copyRows(roster.realms),
          identities: copyRows(roster.identities),
          languageFamilies: copyRows(roster.languageFamilies),
        }),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create, homelandPoint, homelandRing, powerValue, powerText, POWER_KEYS, POWER_RANGES };
  }));
