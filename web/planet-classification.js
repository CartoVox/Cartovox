/* CartoVox planet-profile and geography composition controller. */
(function attachAtlasPlanetClassification(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlanetClassification = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function planetClassificationModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      const storage = (() => {
        try { return context.storage || globalThis.localStorage; } catch (_error) { return null; }
      })();
      const PROFILE_STORE = 'fantasymap.planetProfile';
      let restoredProfile = null;
      try { restoredProfile = storage?.getItem(PROFILE_STORE); } catch (_error) {}
      function saveProfile() {
        try { storage?.setItem(PROFILE_STORE, taxonomy.profile); } catch (_error) {}
      }
      const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
      // Interface text in the reader's language (web/interface-language.js).
      const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
        ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      // A profile's name and tip as the reader's language says them: the
      // catalogue carries each one's message beside its English
      // (world/ui_text.py sidecars), said at display so a language switch
      // only has to draw the pills again.
      const said = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
      const taxonomy = {
        catalog: null,
        profile: 'earthlike',
        resolved: null,
      };
      const ownedListeners = [];
      let initialized = false;
      let loadPromise = null;
      let readyPromise = null;
      let resolveVersion = 0;
      const trackWork = (task, options) => Helpers.trackWork(task, options);

      function listen(target, type, handler, options) {
        if (!target || typeof target.addEventListener !== 'function') return;
        target.addEventListener(type, handler, options);
        ownedListeners.push({ target, type, handler, options });
      }

      async function loadPlanetTaxonomy() {
        if (taxonomy.catalog) return taxonomy.catalog;
        if (loadPromise) return loadPromise;
        loadPromise = (async () => {
          const response = await request('/api/planet-classes');
          taxonomy.catalog = await response.json();
          return taxonomy.catalog;
        })();
        try {
          return await loadPromise;
        } finally {
          loadPromise = null;
        }
      }

      function planetProfileForPreset(presetId) {
        const catalog = taxonomy.catalog;
        if (!catalog) return null;
        return catalog.planet_profiles.find(
          profile => profile.preset === presetId) || null;
      }

      function geographyIds() {
        return taxonomy.catalog
          ? new Set(taxonomy.catalog.geographies.map(row => row.id)) : null;
      }

      /* The display name of a planet profile. The strip's composed world
         shape reads "<geography> · <planet>", and Earth-like is the absence
         of a claim rather than half of one, so it returns nothing. */
      function planetProfileName(profileId) {
        const id = profileId || taxonomy.profile;
        if (!id || id === 'earthlike') return '';
        const entry = (taxonomy.catalog?.planet_profiles || [])
          .find(profile => profile.profile_id === id);
        return entry ? said(entry).name : '';
      }

      /* Whatever else is showing the current planet — today the strip's
         world-shape button — is told when it changes, rather than polling. */
      function announce(options = {}) {
        context.onProfileChange?.(taxonomy.profile, options);
      }

      function renderPlanetPills() {
        const host = doc.getElementById('planet-pills');
        const catalog = taxonomy.catalog;
        if (!host || !catalog) return;
        const profiles = catalog.planet_profiles.map(said);
        const picks = profiles.filter(profile => profile.profile_id !== taxonomy.profile).slice(0, 4);
        const active = profiles.find(profile => profile.profile_id === taxonomy.profile);
        const order = active ? [active, ...profiles.filter(profile => profile !== active)] : profiles;
        host.innerHTML = order.map(profile =>
          `<button class="pill-btn ${profile.profile_id === taxonomy.profile ? 'active' : ''}"`
          + (profile.profile_id === taxonomy.profile || picks.includes(profile) ? '' : ' hidden')
          + ` data-profile="${escapeHtml(profile.profile_id)}" title="${
            escapeHtml(profile.tip || profile.summary)}">`
          + `${escapeHtml(profile.name)}</button>`).join('');
        const options = doc.getElementById('planet-options');
        if (options) options.innerHTML = profiles.map(profile =>
          `<button type="button" data-planet="${escapeHtml(profile.profile_id)}" aria-pressed="${profile.profile_id === taxonomy.profile}">
             <strong>${escapeHtml(profile.name)}</strong><span>${escapeHtml(profile.summary || profile.tip)}</span>
           </button>`).join('');
      }

      /* The geography half of the pair, as the resolver will accept it.
         A planetary preset id can still be sitting in state -- from a saved
         world, a shared link or a recipe -- and sending it asked the server
         to resolve "no geography preset named ice_age", which 400s and left
         the card showing an error for a pair the author never chose. */
      function geographyForResolve() {
        const chosen = state.activePreset || 'balanced';
        const known = geographyIds();
        if (!known || known.has(chosen)) return chosen;
        return 'balanced';
      }

      async function resolvePlanetComposition() {
        const card = doc.getElementById('planet-class-card');
        if (!card) return;
        const requestVersion = ++resolveVersion;
        try {
          // The card keeps the previous planet's reading, dimmed, until the
          // new pair resolves; a resolve is quick, so no held notice.
          const { response, data } = await trackWork(async () => {
            const answer = await request('/api/planet-classes/resolve', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                planet_profile: taxonomy.profile,
                geography: geographyForResolve(),
              }),
            });
            return { response: answer, data: await answer.json() };
          }, { region: card, notice: false });
          if (!response.ok) {
            throw new Error(data.error || t('that combination is not buildable'));
          }
          if (requestVersion !== resolveVersion) return;
          taxonomy.resolved = data;
          renderPlanetClassCard(data);
        } catch (error) {
          if (requestVersion !== resolveVersion) return;
          taxonomy.resolved = null;
          card.textContent = error.message;
        }
      }

      function renderPlanetClassCard(resolved) {
        const card = doc.getElementById('planet-class-card');
        // The stages, clash notes and limits carry their messages
        // (world/planet_classes.py); the resolved config stays as sent.
        const data = said(resolved);
        const found = (taxonomy.catalog?.classes || [])
          .find(row => row.class_id === data.class_id);
        const entry = found ? said(found) : null;
        card.innerHTML = '';

        const head = doc.createElement('div');
        head.className = 'planet-class-head';
        head.innerHTML =
          `<span class="planet-code">${escapeHtml(data.code)}</span>`
          + `<strong>${escapeHtml(entry ? entry.name : data.class_id)}</strong>`;
        card.appendChild(head);

        if (entry) {
          const summary = doc.createElement('p');
          summary.className = 'side-note';
          summary.textContent = entry.summary;
          card.appendChild(summary);
        }

        const disabled = data.capabilities.disabled || [];
        if (disabled.length) {
          const list = doc.createElement('ul');
          list.className = 'planet-disabled';
          data.capabilities.stages.filter(stage => stage.state === 'inapplicable')
            .forEach(stage => {
              const item = doc.createElement('li');
              item.innerHTML =
                `<strong>${escapeHtml(t('{stage} is off', { stage: stage.label }))}</strong> — `
                + escapeHtml(stage.reason);
              list.appendChild(item);
            });
          card.appendChild(list);
        }

        if (data.overridden.length) {
          const clash = doc.createElement('ul');
          clash.className = 'planet-overridden';
          data.overridden.forEach(row => {
            const item = doc.createElement('li');
            item.textContent = row.note;
            clash.appendChild(item);
          });
          card.appendChild(clash);
        }

        const limits = doc.createElement('details');
        limits.className = 'planet-limits';
        limits.innerHTML = '<summary data-i18n="What this model does not do">What this model does not do</summary>';
        const list = doc.createElement('ul');
        data.limits.forEach(limit => {
          const item = doc.createElement('li');
          item.textContent = limit;
          list.appendChild(item);
        });
        limits.appendChild(list);
        card.appendChild(limits);
      }

      function planetOverrides() {
        return taxonomy.resolved
          ? { ...(taxonomy.resolved.planet_config || {}) }
          : {};
      }

      async function reset() {
        restoredProfile = null;
        taxonomy.profile = 'earthlike';
        saveProfile();
        renderPlanetPills();
        announce();
        await resolvePlanetComposition();
        return taxonomy.profile;
      }

      /* Choose a planet from somewhere other than the pills — today, from a
         thesis cue that named one. It goes through the same two steps a
         click does, so the card, the resolved config and the overrides the
         next generate uses are all the ones the author can see. */
      async function select(profileId, options = {}) {
        const known = (taxonomy.catalog?.planet_profiles || [])
          .some(profile => profile.profile_id === profileId);
        if (!known) return false;
        restoredProfile = null;
        taxonomy.profile = profileId;
        saveProfile();
        renderPlanetPills();
        announce({ applyStarter: options.applyStarter !== false });
        await resolvePlanetComposition();
        return true;
      }

      async function initializePlanetClassification() {
        const host = doc.getElementById('planet-pills');
        if (!host) return;
        await loadPlanetTaxonomy();
        if (!initialized) return;
        // Legacy planetary presets map to the same profile + geography pair.
        // The geography goes back through the presets controller rather than
        // being assigned here, or the picker keeps a value it no longer has
        // an option for and silently reads as blank.
        const legacy = planetProfileForPreset(state.activePreset);
        if (legacy) {
          taxonomy.profile = legacy.profile_id;
          state.activePreset = 'balanced';
          context.onGeographyReset?.('balanced');
        }
        if (!legacy && restoredProfile && taxonomy.catalog.planet_profiles
          .some(profile => profile.profile_id === restoredProfile)) {
          taxonomy.profile = restoredProfile;
        }
        restoredProfile = null;
        renderPlanetPills();
        announce();
        resolvePlanetComposition();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        const host = doc.getElementById('planet-pills');
        const sheet = doc.getElementById('planet-sheet');
        listen(doc.getElementById('planet-show-all'), 'click', () => {
          sheet.showModal();
          sheet.querySelector('[aria-pressed="true"]')?.focus();
        });
        listen(doc.getElementById('planet-options'), 'click', event => {
          const pick = event.target.closest('[data-planet]');
          if (!pick) return;
          sheet.close();
          Array.from(host.children).find(pill => pill.dataset.profile === pick.dataset.planet)?.click();
          host.querySelector('.active')?.focus();
        });
        listen(host, 'click', event => {
          const pill = event.target.closest?.('.pill-btn');
          if (!pill || !host.contains(pill)) return;
          select(pill.dataset.profile);
        });
        listen(doc.defaultView, 'atlas:interface-language-changed', () => {
          renderPlanetPills();
          if (taxonomy.resolved && doc.getElementById('planet-class-card')) {
            renderPlanetClassCard(taxonomy.resolved);
          }
        });
        readyPromise = initializePlanetClassification().catch(error => {
          const card = doc.getElementById('planet-class-card');
          if (card && initialized) card.textContent = error.message;
        });
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        resolveVersion += 1;
        while (ownedListeners.length) {
          const listener = ownedListeners.pop();
          listener.target.removeEventListener?.(
            listener.type, listener.handler, listener.options);
        }
      }

      const controller = Object.freeze({
        init,
        render: renderPlanetPills,
        dispose,
        load: loadPlanetTaxonomy,
        ready: () => readyPromise || Promise.resolve(),
        profileForPreset: planetProfileForPreset,
        geographyIds,
        profileName: planetProfileName,
        resolve: resolvePlanetComposition,
        renderCard: renderPlanetClassCard,
        overrides: planetOverrides,
        reset,
        select,
        currentProfile: () => taxonomy.profile,
        isInitialized: () => initialized,
      });
      return controller;
    }

    return { create };
  }));
