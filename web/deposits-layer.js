/*
 * CartoVox deposits layer.
 *
 * A tester asked to "precisely pin point amethyst or tin or silver". The
 * server places named mineral and gem deposits from the world's own geology
 * (world/deposits.py, GET /api/worlds/<id>/deposits); this module draws them
 * as pins over the world map, filters them by mineral, status and text, shows
 * a card for the one clicked, and answers the cell inspector's "what lies
 * near here".
 */
(function attachAtlasDeposits(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDeposits = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function depositsModule() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  /* One shape per group so the key reads without colour: metals are
     rounds, gems cut stones, other minerals triangles, oil and gas drops. */
  const SHAPES = Object.freeze({
    metals: 'M0-5a5 5 0 1 1 0 10a5 5 0 1 1 0-10Z',
    gems: 'M0-6 5.4 0 0 6-5.4 0Z',
    other: 'M0-5.6 5.4 4.2H-5.4Z',
    fuels: 'M0-6.2C2.2-2.8 4.6-0.4 4.6 1.8a4.6 4.6 0 1 1-9.2 0C-4.6-0.4-2.2-2.8 0-6.2Z',
  });
  const GROUP_NOUN = Object.freeze({ metals: 'metal', gems: 'gem', other: 'mineral', fuels: 'field' });
  const STORAGE_PREFIX = 'cartovox.depositsOverlay.';
  const SEARCH_LIMIT = 12;

  function shape(group) {
    return SHAPES[group] || SHAPES.other;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const storage = context.storage;
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const mapGeometry = context.mapGeometry || {};
    const currentGeoFrame = context.currentGeoFrame || (() => null);
    const currentMapView = context.currentMapView || (() => null);
    const claimWorldPanel = context.claimWorldPanel || (() => {});
    const displayDistance = context.displayDistance
      || (km => `${Math.round(Number(km))} km`);
    const listeners = [];
    let initialized = false;
    let enabled = false;
    let data = null;
    let loading = null;
    let loadVersion = 0;
    let hidden = new Set();
    let status = '';
    let query = '';
    let activeId = null;
    // The author's changes (deposit-editor.js): edit, move, remove, add.
    const editor = globalThis.AtlasDepositEditor?.create({
      document: doc, state, fetch: request, escapeHtml,
      data: () => data,
      shown,
      reload: () => load({ force: true }),
      saved: answer => {
        data = { ...answer.deposits, worldId: state.activeWorldId };
        render();
        context.changed?.(answer);
      },
      open: id => open(id),
      closeCard: () => closeCard(),
      announce: context.announce,
      hint: context.hint,
      placingChanged: () => {
        context.placingChanged?.();
        // A click is the new spot, also where another pin stands.
        node('deposit-map-overlay')?.classList.toggle('is-placing', Boolean(editor?.isPlacing()));
        syncOwnMap(shown());
      },
    }) || null;

    const node = id => doc.getElementById?.(id) || null;
    // A map of its own open over the World map (a disc, a continent, a
    // region: continent-maps.js): the pins are drawn on it.
    const ownMap = () => {
      const maps = globalThis.AtlasContinentMaps?.instance;
      return maps?.isOpen?.() ? maps : null;
    };
    const discPlane = () => globalThis.AtlasContinentMaps?.discPlane || null;

    function listen(target, type, handler, options) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler, options);
      listeners.push({ target, type, handler, options });
    }

    function storageKey() {
      return `cartovox.depositsOverlay.${state.activeWorldId || 'none'}`;
    }

    function save() {
      if (!state.activeWorldId) return;
      try {
        storage?.setItem(storageKey(), JSON.stringify({
          enabled, hidden: Array.from(hidden), status,
        }));
      } catch (_) { /* local persistence may be unavailable */ }
    }

    function restore() {
      let saved = null;
      try { saved = JSON.parse(storage?.getItem(storageKey()) || 'null'); } catch (_) { saved = null; }
      hidden = new Set(Array.isArray(saved?.hidden) ? saved.hidden.map(String) : []);
      status = ['worked', 'undiscovered', 'known'].includes(saved?.status) ? saved.status : '';
      enabled = Boolean(saved?.enabled);
      query = '';
      activeId = null;
    }

    async function fetchJson(params = '') {
      const response = await request(
        `/api/worlds/${encodeURIComponent(state.activeWorldId)}/deposits?${params}`);
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || t('Could not read deposits'));
      return body;
    }

    function load(options = {}) {
      if (!state.activeWorldId) return Promise.resolve(null);
      if (data?.worldId === state.activeWorldId && !options.force) return Promise.resolve(data);
      if (loading && !options.force) return loading;
      const worldId = state.activeWorldId;
      const version = ++loadVersion;
      setStatusText(t('Placing deposits from this world’s rock, plates and rivers…'));
      loading = fetchJson().then(body => {
        if (version !== loadVersion || state.activeWorldId !== worldId) return null;
        // A flat world's deposits are not read yet: say so, with none of the
        // filters and buttons that would act on them.
        const unavailable = globalThis.AtlasHelpers?.notOnFlatWorld?.(body) || '';
        node('deposits-panel')?.classList.toggle('is-unavailable', Boolean(unavailable));
        if (unavailable) {
          data = null;
          renderPins([]);
          setStatusText(unavailable);
          return null;
        }
        data = { ...body, worldId };
        render();
        return data;
      }).catch(error => {
        if (version === loadVersion) {
          setStatusText(t('Could not place deposits: {error}', { error: error.message }));
        }
        return null;
      }).finally(() => { if (version === loadVersion) loading = null; });
      return loading;
    }

    function minerals() {
      return data?.minerals || [];
    }

    function mineral(id) {
      return minerals().find(row => row.id === id) || null;
    }

    /* A kind's name in the reader's language. The world sends the built-in
       kinds' English names; an author's own kind keeps the name they gave. */
    function kindName(id, fallback = '') {
      const row = mineral(id);
      if (!row) return fallback || id;
      return row.custom || row.authored_name ? row.name : t(row.name);
    }

    function matches(row) {
      if (hidden.has(row.mineral)) return false;
      if (status && row.status !== status) return false;
      if (!query) return true;
      // Each word must begin a word of the deposit: "tin" finds tin and
      // Tinworks, not the continental crust in a reason.
      // The kind and grade in the reader's language as well, so "Zinn"
      // finds tin in German.
      const words = [row.label, row.mineral, row.mineral_name, kindName(row.mineral, row.mineral_name),
        t(row.grade), t(row.status), row.reason, row.grade,
        row.status, row.setting, row.setting === 'alluvial' ? 'placer' : '', row.nearest_settlement?.name].join(' ').toLowerCase()
        .split(/[^\p{L}\p{N}]+/u).filter(Boolean);
      return query.toLowerCase().split(/\s+/).filter(Boolean)
        .every(part => words.some(word => word.startsWith(part)));
    }

    const GRADE_RANK = { legendary: 0, rich: 1, workable: 2, poor: 3 };

    function byInterest(a, b) {
      return Number(b.worked) - Number(a.worked)
        || (GRADE_RANK[a.grade] ?? 9) - (GRADE_RANK[b.grade] ?? 9)
        || String(a.label).localeCompare(String(b.label));
    }

    function shown() {
      return (data?.deposits || []).filter(matches);
    }

    /* A pin's shape: its group's, or the one an author's own kind chose. */
    function pinShape(row) {
      const own = row.shape && globalThis.AtlasDepositEditor;
      if (!own) return shape(row.group);
      return own.shapePath(row.shape) || shape(own.GROUP_OF_SHAPE[row.shape] || row.group);
    }

    function setStatusText(text) {
      const note = node('deposits-summary');
      if (note) note.textContent = text;
    }

    function canShow() {
      const view = currentMapView();
      return Boolean(enabled && data && view && view.layout === 'world-map'
        && view.inspectable !== false && !ownMap());
    }

    function renderFilters() {
      const box = node('deposits-minerals');
      if (!box) return;
      const groups = data?.groups || [];
      box.innerHTML = groups.map(group => {
        const rows = minerals().filter(row => row.group === group.id);
        const on = rows.filter(row => !hidden.has(row.id)).length;
        return `<fieldset class="deposits-group" data-deposit-group-box="${escapeHtml(group.id)}">
          <legend><label data-tip="${escapeHtml(t('Show or hide all {name} deposits on the map and in the results.', {name: t(group.label)}))}"><input type="checkbox" data-deposit-group="${escapeHtml(group.id)}"
            ${on === rows.length ? 'checked' : ''}${on > 0 && on < rows.length ? ' data-mixed="true"' : ''}>
            <svg class="deposits-key-shape" viewBox="-7 -7 14 14" aria-hidden="true"><path d="${shape(group.id)}"/></svg>
            ${escapeHtml(t(group.label))}</label></legend>
          ${rows.map(row => `<label class="deposits-mineral${row.total ? '' : ' is-empty'}"
            data-tip="${escapeHtml(t('Show or hide all {name} deposits on the map and in the results.', {name: kindName(row.id)}))}">
            <input type="checkbox" data-deposit-mineral="${escapeHtml(row.id)}"
              ${hidden.has(row.id) ? '' : 'checked'}>
            <span class="deposits-swatch" style="--deposit-colour:${escapeHtml(row.colour)}"></span>
            <span>${escapeHtml(kindName(row.id))}</span>
            <small title="${escapeHtml(row.custom ? row.note : t(row.note))}">${row.total ? `${row.worked}/${row.total}` : escapeHtml(t('none'))}</small>
          </label>`).join('')}
        </fieldset>`;
      }).join('');
      box.querySelectorAll('[data-mixed]').forEach(input => { input.indeterminate = true; });
    }

    function renderList(rows) {
      const list = node('deposits-results');
      if (!list) return;
      if (!query) {
        list.innerHTML = '';
        list.classList.add('hidden');
        return;
      }
      list.classList.remove('hidden');
      const ranked = rows.slice().sort(byInterest);
      list.innerHTML = ranked.length
        ? ranked.slice(0, SEARCH_LIMIT).map(row => `<li><button type="button" class="deposits-result"
            data-tip="Centre the map on this deposit and open its card." data-deposit-open="${escapeHtml(row.id)}">
            <span class="deposits-swatch" style="--deposit-colour:${escapeHtml(mineral(row.mineral)?.colour || '#999')}"></span>
            <strong>${escapeHtml(row.label)}</strong>
            <small>${escapeHtml(kindName(row.mineral, row.mineral_name))} · ${escapeHtml(t(row.grade))} · ${escapeHtml(t(row.status))}${row.nearest_settlement ? ` · ${escapeHtml(t('{distance} from {name}', { distance: displayDistance(row.nearest_settlement.distance_km), name: row.nearest_settlement.name }))}` : ''}</small>
          </button></li>`).join('')
          + (rows.length > SEARCH_LIMIT ? `<li class="deposits-more">${escapeHtml(t('and {count} more on the map', { count: rows.length - SEARCH_LIMIT }))}</li>` : '')
        : '<li class="deposits-more" data-i18n="No deposit matches.">No deposit matches.</li>';
    }

    /* The pins on a map of its own: drawn through its plane, a click on
       one opening its card. */
    function syncOwnMap(rows) {
      const maps = ownMap();
      if (!maps) return;
      const placing = Boolean(editor?.isPlacing());
      // While a deposit is being placed, a click on the map is its spot.
      maps.setToolLayer?.('deposits', (enabled && data && rows.length) || placing ? {
        points: enabled ? rows.map(row => ({ id: row.id, lat: Number(row.lat), lon: Number(row.lon),
          colour: mineral(row.mineral)?.colour || '#999', shape: pinShape(row) })) : [],
        onPick: id => open(id),
        ...(placing ? { onPlace: (lat, lon) => editor.placeAt(lat, lon) } : {}),
      } : null);
    }

    function renderPins(rows) {
      syncOwnMap(rows);
      const svg = node('deposit-map-overlay');
      if (!svg) return;
      svg.innerHTML = rows.map(row => {
        const colour = mineral(row.mineral)?.colour || '#999';
        const label = `${kindName(row.mineral, row.mineral_name)}: ${row.label} (${t(row.grade)}, ${t(row.status)})`;
        return `<g class="deposit-pin${row.worked ? ' is-worked' : ' is-undiscovered'}${row.id === activeId ? ' is-active' : ''}"
            data-tip="Open the deposit card to inspect its grade and workings." data-deposit-id="${escapeHtml(row.id)}" data-mineral="${escapeHtml(row.mineral)}"
            data-lat="${Number(row.lat)}" data-lon="${Number(row.lon)}"
            tabindex="0" role="button" aria-label="${escapeHtml(label)}"
            style="--deposit-colour:${escapeHtml(colour)}">
          <title>${escapeHtml(label)}</title>
          <g class="plate-mark"><path class="deposit-pin-halo" d="${pinShape(row)}"/>
          <path class="deposit-pin-shape" d="${pinShape(row)}"/></g>
        </g>`;
      }).join('');
      sync();
    }

    function render() {
      const button = node('btn-deposits');
      button?.setAttribute('aria-pressed', String(enabled));
      const statusSelect = node('deposits-status');
      if (statusSelect && statusSelect.value !== status) statusSelect.value = status;
      if (!data) {
        renderPins([]);
        return;
      }
      renderFilters();
      const rows = shown();
      const worked = rows.filter(row => row.worked).length;
      setStatusText(data.total
        ? t('Showing {shown} of {total} deposits · {worked} worked', { shown: rows.length, total: data.total, worked })
        : t('This world’s rock holds no deposit rich enough to pin.'));
      const authoring = node('deposits-authoring-status');
      if (authoring) {
        const failed = (data.authored_requests || []).filter(row => row.status === 'unplaced');
        authoring.classList.toggle('hidden', !failed.length);
        authoring.textContent = failed.length
          ? t('{count} requested deposits could not be placed on land: {minerals}. Move the described region or raise its ground, then rebuild.', {
            count: failed.length, minerals: [...new Set(failed.map(row => kindName(row.mineral)))].join(', ') }) : '';
      }
      renderList(rows);
      renderPins(enabled ? rows : []);
      editor?.renderPanel();
    }

    function sync() {
      const svg = node('deposit-map-overlay');
      const image = node('active-map-img');
      if (!svg) return;
      const visible = canShow();
      svg.classList.toggle('hidden', !visible);
      if (!visible || !image) return;
      const plate = mapGeometry.geoRectInLayout?.(image, currentGeoFrame());
      if (!plate || !(plate.width > 0) || !(plate.height > 0)) return;
      // Laid out at its size on screen and placed by a translation, as the
      // landmarks (world-exploration.js syncLoreOverlay): as sharp as the map
      // at any zoom, each pin its size on screen (.plate-mark).
      fit(plate);
      svg.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.querySelectorAll('.deposit-pin').forEach(pin => {
        const fraction = mapGeometry.latLonToFraction?.(Number(pin.dataset.lat), Number(pin.dataset.lon));
        if (!fraction || !Number.isFinite(fraction.x) || !Number.isFinite(fraction.y)) {
          pin.setAttribute('visibility', 'hidden');
          return;
        }
        pin.removeAttribute('visibility');
        pin.setAttribute('transform',
          `translate(${(fraction.x * plate.width).toFixed(2)} ${(fraction.y * plate.height).toFixed(2)})`);
      });
    }

    function fit(plate) {
      mapGeometry.fitPlateOverlay?.(node('deposit-map-overlay'), plate, state.mapZoom || 1);
    }

    /* A zoom or pan that comes to rest: refit for the new zoom without
       placing the pins again. */
    function refit() {
      const svg = node('deposit-map-overlay');
      const image = node('active-map-img');
      if (!svg || !image || svg.classList.contains('hidden')) return;
      const plate = mapGeometry.geoRectInLayout?.(image, currentGeoFrame());
      if (plate && plate.width > 0 && plate.height > 0) fit(plate);
    }

    function showPanel() {
      const panel = node('deposits-panel');
      if (!panel) return;
      claimWorldPanel('deposits-panel');
      panel.classList.remove('hidden');
    }

    function setEnabled(value) {
      enabled = Boolean(value && state.activeWorldId);
      if (enabled) {
        showPanel();
        load().then(render);
      } else {
        node('deposits-panel')?.classList.add('hidden');
        closeCard();
      }
      render();
      save();
    }

    function coordinates(row) {
      const lat = Number(row.lat), lon = Number(row.lon);
      // A disc is flat: a place on it is so far from its hub.
      const disc = ownMap()?.disc?.();
      if (disc?.globe_radius_km && discPlane()) return discPlane().where(disc, lat, lon);
      return `${decimalText(Math.abs(lat).toFixed(2))}°${lat >= 0 ? 'N' : 'S'} · ${decimalText(Math.abs(lon).toFixed(2))}°${lon >= 0 ? 'E' : 'W'}`;
    }

    function closeCard() {
      activeId = null;
      node('deposit-card')?.classList.add('hidden');
      node('deposit-map-overlay')?.querySelectorAll('.deposit-pin.is-active')
        .forEach(pin => pin.classList.remove('is-active'));
    }

    function open(id) {
      const row = (data?.deposits || []).find(item => item.id === id)
        || (data?.deposits || []).find(item => item.edit_id === id);
      const card = node('deposit-card');
      if (!row || !card) return false;
      activeId = row.id;
      showPanel();
      const spec = mineral(row.mineral) || {};
      const town = row.nearest_settlement;
      const reach = town
        ? `${escapeHtml(t('{distance} from {name}', { distance: displayDistance(town.distance_km), name: town.name }))}${town.tier ? ` (${escapeHtml(town.tier.toLowerCase())})` : ''}`
        : escapeHtml(t('No settlement on this world yet'));
      const meaning = row.name_meaning
        ? `<p class="deposit-card-meaning">“${escapeHtml(row.name_meaning)}”${row.name_say ? `, ${escapeHtml(t('said {sound}', { sound: row.name_say }))}` : ''}</p>` : '';
      card.innerHTML = `
        <div class="deposit-card-head">
          <span class="deposits-swatch" style="--deposit-colour:${escapeHtml(spec.colour || '#999')}"></span>
          <div><span class="eyebrow">${escapeHtml(kindName(row.mineral, row.mineral_name))} · ${escapeHtml(t(GROUP_NOUN[row.group] || 'deposit'))}</span>
            <strong id="deposit-card-name">${escapeHtml(row.label)}</strong></div>
          <button type="button" class="icon-btn" data-deposit-action="close" data-panel-close aria-label="Close deposit card" data-i18n-attrs="aria-label">×</button>
        </div>
        <p class="deposit-card-reason">${escapeHtml(row.reason.charAt(0).toUpperCase() + row.reason.slice(1))}.</p>
        <p>${escapeHtml(t('Confidence'))} · ${escapeHtml(row.origin === 'authored'
          ? t('Author placed') : t('Estimated from geology. Grade describes richness, not certainty.'))}</p>
        ${meaning}
        <div class="deposit-card-chips">
          ${row.origin === 'authored' ? '<span class="deposit-chip" data-i18n="Author placed">Author placed</span>' : ''}
          ${editor?.cardChips(row) || ''}
          <span class="deposit-chip grade-${escapeHtml(row.grade)}">${escapeHtml(row.grade)}</span>
          <span class="deposit-chip">${escapeHtml(row.size)}</span>
          <span class="deposit-chip status-${escapeHtml(row.status)}">${escapeHtml(row.worked ? t('worked') : row.status === 'known' ? t('known') : t('undiscovered'))}</span>
        </div>
        ${editor?.cardNotes(row) || ''}
        <dl class="deposit-card-facts">
          <dt data-i18n="Nearest town">Nearest town</dt><dd>${reach}</dd>
          <dt data-i18n="Where">Where</dt><dd>${escapeHtml(coordinates(row))}${row.offshore ? ` · ${escapeHtml(t('offshore, {depth} m of water', { depth: String(row.depth_m) }))}` : ''}</dd>
          <dt data-i18n="Status">Status</dt><dd>${escapeHtml(row.author_status === 'worked'
            ? t('Worked: so the author says.')
            : row.status === 'known' ? t('Known: found, but nobody works it.')
              : row.worked ? t('Worked: within reach of a town or road.')
                : t('Undiscovered: too remote, unsettled or ice-bound to be worked yet.'))}</dd>
        </dl>
        <div class="deposit-card-actions">
          <button type="button" class="btn btn-primary btn-sm" data-deposit-action="centre" data-i18n="Centre">Centre</button>
          ${ownMap() ? '' : '<button type="button" class="btn btn-ghost btn-sm" data-deposit-action="measure" data-i18n="Measure from here">Measure from here</button>'}
          <button type="button" class="btn btn-ghost btn-sm" data-deposit-action="inspect" data-i18n="Inspect the ground">Inspect the ground</button>
          ${editor?.cardActions() || ''}
        </div>`;
      card.classList.remove('hidden');
      node('deposit-map-overlay')?.querySelectorAll('.deposit-pin').forEach(pin =>
        pin.classList.toggle('is-active', pin.dataset.depositId === row.id));
      return true;
    }

    function act(action) {
      const row = (data?.deposits || []).find(item => item.id === activeId);
      if (action === 'close') { closeCard(); return; }
      if (!row) return;
      if (['edit', 'move', 'remove'].includes(action)) { editor?.act(action, row); return; }
      // On a map of its own the place is found there, and read.
      if ((action === 'centre' || action === 'inspect') && ownMap()?.focusPlace?.(row.lat, row.lon)) return;
      if (action === 'centre') context.focusCoordinate?.(row.lat, row.lon);
      if (action === 'measure') context.measureFrom?.(row.lat, row.lon);
      if (action === 'inspect') context.inspectCell?.(row.lat, row.lon, row.label);
    }

    /* The cell inspector's "deposits near here": asked of the server so the
       radius follows the world's own cells. */
    async function near(lat, lon) {
      if (!state.activeWorldId) return [];
      const worldId = state.activeWorldId;
      const body = await fetchJson(`lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`);
      return state.activeWorldId === worldId ? (body.deposits || []) : [];
    }

    /* Open one deposit from elsewhere (the cell inspector): the layer comes
       on so its pin is there to see. */
    async function reveal(id) {
      if (!enabled) {
        enabled = true;
        save();
      }
      await load();
      render();
      return open(id);
    }

    /* "Add a deposit here" from the cell inspector: the layer comes on and
       the new deposit's form opens at the point. */
    async function addAt(lat, lon) {
      if (!enabled) {
        enabled = true;
        save();
      }
      showPanel();
      await load();
      render();
      editor?.addAt(lat, lon);
    }

    function reset() {
      loadVersion += 1;
      editor?.reset();
      data = null;
      loading = null;
      restore();
      node('deposit-card')?.classList.add('hidden');
      if (enabled && state.activeWorldId) load().then(render);
      else {
        node('deposits-panel')?.classList.add('hidden');
        render();
      }
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(doc, 'atlas:wildlife-saved', ({detail}) => {
        if (!data?.edits || data.worldId !== detail.worldId) return;
        data.edits.species = [
          ...(data.edits.species || []).filter(row => row.group !== 'author_species'),
          ...detail.species.map(row => ({id: row.id, name: row.name, group: 'author_species',
            sea: row.domain === 'sea'})),
        ];
      });
      listen(node('btn-deposits'), 'click', () => {
        const panel = node('deposits-panel');
        const panelOpen = panel && !panel.classList.contains('hidden');
        // A layer left on behind another panel brings its panel back first.
        if (enabled && !panelOpen) showPanel();
        else setEnabled(!enabled);
        // The panel it opens is where the author works next, so the menu
        // holding the button steps out of its way (Tools closes itself on a
        // choice, map-dock.js; this covers Map appearance, its old home).
        if (enabled) {
          const menu = node('map-view-menu');
          if (menu?.open) menu.open = false;
        }
      });
      listen(node('btn-close-deposits'), 'click', async () => {
        if (!editor || await editor.mayLeave()) setEnabled(false);
      });
      listen(node('deposits-search'), 'input', event => {
        query = String(event.target.value || '').trim();
        render();
      });
      listen(node('deposits-status'), 'change', event => {
        status = String(event.target.value || '');
        render();
        save();
      });
      listen(node('deposits-minerals'), 'change', event => {
        const group = event.target.closest?.('[data-deposit-group]')?.dataset.depositGroup;
        const id = event.target.closest?.('[data-deposit-mineral]')?.dataset.depositMineral;
        if (group) {
          minerals().filter(row => row.group === group).forEach(row => {
            if (event.target.checked) hidden.delete(row.id); else hidden.add(row.id);
          });
        } else if (id) {
          if (event.target.checked) hidden.delete(id); else hidden.add(id);
        } else return;
        render();
        save();
      });
      listen(node('btn-deposits-only-all'), 'click', () => {
        hidden = new Set();
        render();
        save();
      });
      listen(node('deposits-results'), 'click', event => {
        const id = event.target.closest?.('[data-deposit-open]')?.dataset.depositOpen;
        if (!id || !open(id)) return;
        const row = data.deposits.find(item => item.id === id);
        if (!ownMap()?.focusPlace?.(row.lat, row.lon)) context.focusCoordinate?.(row.lat, row.lon);
      });
      listen(node('deposit-card'), 'click', event => {
        const action = event.target.closest?.('[data-deposit-action]')?.dataset.depositAction;
        if (action) act(action);
      });
      const overlay = node('deposit-map-overlay');
      listen(overlay, 'pointerdown', event => event.stopPropagation());
      const activate = async event => {
        const pin = event.target.closest?.('[data-deposit-id]');
        if (pin && (!editor || await editor.mayLeave())) open(pin.dataset.depositId);
      };
      listen(overlay, 'click', activate);
      listen(overlay, 'keydown', event => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          activate(event);
        }
      });
      listen(doc, 'cartovox:projection-changed', sync);
      listen(doc, 'cartovox:own-map', render);
      listen(doc, 'cartovox:map-turned', sync);
      listen(doc, 'cartovox:map-moved', refit);
      editor?.init();
      return controller;
    }

    function dispose() {
      for (const entry of listeners.splice(0).reverse()) {
        entry.target.removeEventListener?.(entry.type, entry.handler, entry.options);
      }
      editor?.dispose();
      initialized = false;
    }

    const controller = {
      init, dispose, load, reset, render, sync, near, open, reveal, addAt,
      setEnabled,
      // A click on the World map while a deposit is being placed (map-interactions.js).
      isPlacing: () => Boolean(editor?.isPlacing()),
      placeAt: (lat, lon) => editor?.placeAt(lat, lon),
      isEnabled: () => enabled,
      shown,
      setQuery: value => { query = String(value || '').trim(); render(); },
      only: ids => {
        const keep = new Set(ids || []);
        hidden = new Set(minerals().map(row => row.id).filter(id => !keep.has(id)));
        render();
        save();
      },
    };
    return controller;
  }

  return { create, SHAPES, STORAGE_PREFIX };
}));
