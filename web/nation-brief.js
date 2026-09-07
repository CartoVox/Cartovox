/* Atlas Studio authored realms, homelands, language intent and ground checks. */
(function attachAtlasNationBrief(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNationBrief = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function nationBriefModule() {
    'use strict';

    const STORE = 'atlas.nationBrief';
    const NUMERIC_FIELDS = new Set(['lat', 'lon', 'radius_km']);
    const DEFAULT_IDENTITIES = Object.freeze([
      { id: 'maritime', label: 'Maritime' },
      { id: 'agrarian', label: 'Agrarian' },
      { id: 'pastoral', label: 'Pastoral' },
      { id: 'mercantile', label: 'Mercantile' },
      { id: 'industrial', label: 'Industrial' },
      { id: 'magical', label: 'Magical' },
    ]);
    const DEFAULT_LANGUAGE_FAMILIES = Object.freeze([
      ['vahlen', 'Vahlen'], ['aeloria', 'Aeloria'], ['qadir', 'Qadir'],
      ['shen', 'Shen'], ['motu', 'Motu'], ['khorash', 'Khorash'],
    ].map(([id, label]) => ({ id, label })));

    function copyRows(rows) {
      return Array.isArray(rows) ? JSON.parse(JSON.stringify(rows)) : [];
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
      const brief = {
        realms: [],
        identities: copyRows(DEFAULT_IDENTITIES),
        languageFamilies: copyRows(DEFAULT_LANGUAGE_FAMILIES),
      };
      const ownedListeners = [];
      let initialized = false;
      let vocabularyVersion = 0;
      let checkVersion = 0;

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      function read() {
        try {
          const saved = JSON.parse(storage.getItem(STORE) || '{}');
          return copyRows(saved.realms);
        } catch (error) {
          return [];
        }
      }

      function save() {
        try {
          storage.setItem(STORE, JSON.stringify({ realms: brief.realms }));
        } catch (error) { /* private mode retains the in-memory brief */ }
      }

      function payload() {
        const realms = brief.realms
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
            if (Number.isFinite(realm.lat) && Number.isFinite(realm.lon)) {
              result.homeland = { lat: realm.lat, lon: realm.lon };
              if (Number.isFinite(realm.radius_km)) {
                result.homeland.radius_km = realm.radius_km;
              }
            }
            return result;
          });
        return realms.length ? { realms } : null;
      }

      function render() {
        const host = doc.getElementById?.('nation-brief-realms');
        const count = doc.getElementById?.('nation-brief-count');
        if (!host) return;
        if (count) {
          const named = brief.realms.filter(
            realm => (realm.name || '').trim()).length;
          count.textContent = named ? `${named} described` : 'none yet — describe your empires here';
        }
        host.innerHTML = brief.realms.map((realm, index) => `
          <div class="nation-realm" data-realm-index="${index}">
            <div class="nation-realm-row">
              <input data-realm-field="name" placeholder="Realm name"
                     value="${escapeHtml(realm.name || '')}" maxlength="120">
              <input data-realm-field="capital" placeholder="Capital"
                     value="${escapeHtml(realm.capital || '')}" maxlength="120">
              <button type="button" class="icon-btn" data-realm-remove
                      aria-label="Remove this realm">×</button>
            </div>
            <div class="nation-realm-row">
              <select data-realm-field="identity" aria-label="Realm identity">
                <option value="">No particular identity</option>
                ${brief.identities.map(row => `
                  <option value="${escapeHtml(row.id)}"
                    ${realm.identity === row.id ? 'selected' : ''}
                    title="${escapeHtml(row.needs || '')}">${escapeHtml(row.label)}</option>`).join('')}
              </select>
              <input data-realm-field="lat" type="number" step="0.1"
                     min="-90" max="90" aria-label="Homeland latitude"
                     placeholder="homeland lat" value="${realm.lat ?? ''}">
              <input data-realm-field="lon" type="number" step="0.1"
                     min="-180" max="180" aria-label="Homeland longitude"
                     placeholder="lon" value="${realm.lon ?? ''}">
              <input data-realm-field="radius_km" type="number" step="50"
                     min="1" aria-label="Homeland radius in kilometres"
                     placeholder="radius km" value="${realm.radius_km ?? ''}">
            </div>
            <div class="nation-realm-row">
              <select data-realm-field="language_family"
                      aria-label="Realm language family"
                      title="Language family for this realm">
                <option value="">Use World Brief and geography</option>
                ${familyOptions(realm.language_family)}
              </select>
              <select data-realm-field="language_family_mode"
                      aria-label="Language family strength"
                      title="Prefer may yield to geographic sharing; Lock is exact"
                      ${realm.language_family ? '' : 'disabled'}>
                <option value="prefer"
                  ${(realm.language_family_mode || 'prefer') === 'prefer' ? 'selected' : ''}>Prefer family</option>
                <option value="lock"
                  ${realm.language_family_mode === 'lock' ? 'selected' : ''}>Lock family</option>
              </select>
            </div>
          </div>`).join('') || '<p class="side-note">No realms yet.</p>';
      }

      /* The installed families, then the author's own tongues from the
         World Brief on the same sheet (or the saved world's). */
      function tongueRows() {
        const fromBrief = (state.activeBrief?.naming?.tongues || [])
          .filter(row => row && row.id)
          .map(row => ({ id: `tongue:${row.id}`, label: row.name || row.id,
            description: 'A tongue you defined', custom: true }));
        const known = new Set(fromBrief.map(row => row.id));
        const fromWorld = brief.languageFamilies.filter(row => row.custom && !known.has(row.id));
        return fromBrief.concat(fromWorld);
      }

      function familyOptions(selected) {
        const option = row => `
                  <option value="${escapeHtml(row.id)}"
                    ${selected === row.id ? 'selected' : ''}
                    title="${escapeHtml(row.description || '')}">${escapeHtml(row.label)}</option>`;
        const installed = brief.languageFamilies.filter(row => !row.custom).map(option).join('');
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
          host.innerHTML = '<p class="side-note">Nothing to check yet.</p>';
          return;
        }
        const order = { impossible: 0, compromised: 1, satisfied: 2 };
        rows.sort((first, second) =>
          (order[first.verdict] ?? 3) - (order[second.verdict] ?? 3));
        host.innerHTML = rows.map(row => `
          <div class="verdict verdict-${escapeHtml(row.verdict)}">
            <span class="verdict-tag">${escapeHtml(row.verdict)}</span>
            <span>${row.realm ? `<strong>${escapeHtml(row.realm)}</strong> — ` : ''}
              ${escapeHtml(row.detail)}
              ${row.remedy
                ? `<em class="verdict-remedy">${escapeHtml(row.remedy)}</em>`
                : ''}
            </span>
          </div>`).join('');
      }

      function updateField(target) {
        const field = target?.dataset?.realmField;
        if (!field) return false;
        const index = Number(
          target.closest?.('[data-realm-index]')?.dataset.realmIndex);
        if (!Number.isInteger(index) || !brief.realms[index]) return false;
        const value = target.value;
        brief.realms[index][field] = NUMERIC_FIELDS.has(field)
          ? (value === '' ? undefined : Number(value))
          : value;
        if (field === 'language_family' && !value) {
          brief.realms[index].language_family_mode = 'prefer';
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
        const named = brief.realms.filter(
          realm => (realm.name || '').trim()).length;
        count.textContent = named ? `${named} described` : 'none yet — describe your empires here';
      }

      function addRealm() {
        brief.realms.push({
          name: '', capital: '', identity: '', language_family: '',
          language_family_mode: 'prefer',
        });
        invalidateCheck();
        save();
        render();
      }

      function clear() {
        brief.realms = [];
        invalidateCheck();
        save();
        render();
        return true;
      }

      /* A normalised nation brief (from a world recipe or a saved world)
         back into editor rows. Unreadable realms are dropped one at a time. */
      function replace(document) {
        const rows = Array.isArray(document?.realms) ? document.realms : [];
        brief.realms = rows
          .filter(realm => realm && typeof realm === 'object'
            && String(realm.name || '').trim())
          .slice(0, 24)
          .map((realm) => {
            const row = {
              name: String(realm.name || ''),
              capital: String(realm.capital || ''),
              identity: String(realm.identity || ''),
              language_family: String(realm.language_family || ''),
              language_family_mode: String(realm.language_family_mode || 'prefer'),
            };
            if (realm.id) row.id = String(realm.id);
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
        return brief.realms.length;
      }

      async function check() {
        const host = doc.getElementById?.('nation-brief-verdicts');
        const candidate = payload();
        if (!candidate) {
          if (host) {
            host.innerHTML = '<p class="side-note">Describe a realm first.</p>';
          }
          return null;
        }
        const worldId = state.activeWorldId;
        if (!worldId) {
          if (host) {
            host.innerHTML = '<p class="side-note">Open a world to check these '
              + 'against real ground. The brief is still carried into the next '
              + 'world you generate.</p>';
          }
          return null;
        }
        const version = ++checkVersion;
        if (host) {
          host.innerHTML = '<p class="side-note">Checking against the ground…</p>';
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
            throw new Error(data.error || 'could not check the brief');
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
        brief.identities = copyRows(DEFAULT_IDENTITIES);
        brief.languageFamilies = copyRows(DEFAULT_LANGUAGE_FAMILIES);
        render();
        if (!worldId) {
          return null;
        }
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(worldId)}/nation-brief`);
          const data = await response.json();
          if (!response.ok) {
            throw new Error(data.error || 'could not load nation vocabularies');
          }
          if (!initialized || version !== vocabularyVersion
              || state.activeWorldId !== worldId) return null;
          brief.identities = copyRows(data.identities?.length
            ? data.identities : DEFAULT_IDENTITIES);
          brief.languageFamilies = copyRows(data.language_families?.length
            ? data.language_families : DEFAULT_LANGUAGE_FAMILIES);
          render();
          return data;
        } catch (error) {
          if (initialized && version === vocabularyVersion) render();
          return null;
        }
      }

      function handleInput(event) {
        if (updateField(event.target)) updateCount();
      }

      function handleChange(event) {
        if (!updateField(event.target)) return;
        if (event.target.dataset.realmField === 'language_family') render();
      }

      /* Ask before throwing work away. Without a dialog to ask through (a
         headless test), the action simply runs. */
      function confirmThen(options, action) {
        const ask = context.requestConfirmation
          || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
        if (typeof ask !== 'function') { action(); return; }
        Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });
      }

      function handleClick(event) {
        if (!event.target.closest?.('[data-realm-remove]')) return;
        const index = Number(
          event.target.closest?.('[data-realm-index]')?.dataset.realmIndex);
        if (!Number.isInteger(index) || !brief.realms[index]) return;
        const realm = brief.realms[index];
        confirmThen({
          eyebrow: 'Nations',
          title: `Remove the realm${realm.name ? ` “${realm.name}”` : ''}?`,
          description: 'Its capital, identity and everything described for it go.',
          confirmLabel: 'Remove realm',
        }, () => {
          if (brief.realms[index] !== realm) return;
          brief.realms.splice(index, 1);
          invalidateCheck();
          save();
          render();
        });
      }

      function init() {
        if (initialized) return controller;
        const host = doc.getElementById?.('nation-brief-realms');
        if (!host) return controller;
        initialized = true;
        brief.realms = read();
        listen(doc.getElementById?.('btn-add-realm'), 'click', addRealm);
        listen(doc.getElementById?.('btn-check-realms'), 'click', check);
        listen(host, 'input', handleInput);
        listen(host, 'change', handleChange);
        listen(host, 'click', handleClick);
        render();
        request('/api/workflows').catch(() => null);
        refresh();
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        vocabularyVersion += 1;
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
        state: () => ({
          realms: copyRows(brief.realms),
          identities: copyRows(brief.identities),
          languageFamilies: copyRows(brief.languageFamilies),
        }),
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
