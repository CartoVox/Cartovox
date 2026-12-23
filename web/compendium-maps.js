/* The Compendium's maps, read by era.
 *
 * "Current day" lists the saved maps of the world as it was built, grouped by
 * the map library's own groups (world/map_catalog.py). "Past eras" lists the
 * Chronicle's eras oldest first, each with the base map the Chronicle reads it
 * on and the event geometry it holds, followed by the era's own info. Reading
 * is all this page does: the choice of era stays in this browser, keyed by the
 * world's id, never in the saved world. */
(function attachAtlasCompendiumMaps(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCompendiumMaps = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function compendiumMapsModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  const MODE_KEY = 'cartovox.compendiumMapsEra';
  const MODES = Object.freeze(['current', 'past']);
  const PLATE_WIDTH = 1000;
  const PLATE_HEIGHT = 500;

  function number(value) {
    if (value === null || value === undefined || value === '') return null;
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }

  function normalMode(value) {
    return MODES.includes(String(value)) ? String(value) : 'current';
  }

  /* The chosen way to read each world in this browser, by world id. A page
     choice, not a world fact: a saved world never carries it. */
  function readModes(storage) {
    try {
      const raw = storage?.getItem?.(MODE_KEY);
      const parsed = raw ? JSON.parse(raw) : null;
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
    } catch (_error) {
      return {};
    }
  }

  function modeFor(worldId, storage) {
    if (!worldId) return 'current';
    return normalMode(readModes(storage)[String(worldId)]);
  }

  function rememberMode(worldId, mode, storage) {
    if (!worldId) return 'current';
    const chosen = normalMode(mode);
    try {
      const stored = readModes(storage);
      stored[String(worldId)] = chosen;
      storage?.setItem?.(MODE_KEY, JSON.stringify(stored));
    } catch (_error) {
      // A full or blocked store only costs the memory.
    }
    return chosen;
  }

  /* The Chronicle's eras, oldest first: its own order, then the earliest
     dated era, then creation, then the title so the list never wobbles. */
  function orderedEras(data) {
    const rows = Array.isArray(data?.eras)
      ? data.eras.filter(row => row && typeof row === 'object') : [];
    const key = (row, field) => number(row?.[field]);
    return rows.slice().sort((left, right) => (
      (key(left, 'order') ?? Number.MAX_SAFE_INTEGER)
        - (key(right, 'order') ?? Number.MAX_SAFE_INTEGER)
      || (key(left, 'start_year') ?? Number.MAX_SAFE_INTEGER)
        - (key(right, 'start_year') ?? Number.MAX_SAFE_INTEGER)
      || (key(left, 'created_at') ?? 0) - (key(right, 'created_at') ?? 0)
      || String(left.title || '').localeCompare(String(right.title || ''))
    ));
  }

  /* History years in the world calendar (web/world-calendar.js, FK-12);
     unset, exactly as the history counts them. */
  const calendar = () => globalThis.AtlasWorldCalendar;
  const told = (row, field) => calendar()?.told?.(row, field) ?? String(row?.[field] ?? '');

  function eraDate(era) {
    const label = String(era?.year_label || '').trim();
    return label && label !== 'Undated' ? (calendar()?.eraLabel?.(label) ?? label) : t('Undated');
  }

  function eventDate(event, era) {
    const year = number(event?.year);
    return year === null ? eraDate(era) : t('Year {year}', {year: calendar()?.year?.(year) ?? year});
  }

  /* The marks a past era's map carries: its own events, and the lasting
     events of earlier eras it lives among (as the Chronicle reads them). */
  function eraEvents(eras, index) {
    const rows = [];
    (eras || []).forEach((era, at) => {
      (Array.isArray(era?.events) ? era.events : []).forEach(event => {
        if (at === index) rows.push({event, era, inherited: false});
        else if (at < index && event?.persistent
          && event?.canon_status !== 'generated_proposal') {
          rows.push({event, era, inherited: true});
        }
      });
    });
    return rows;
  }

  function eventMarkup(event, project, annotations, inherited = false) {
    const geometry = event?.geometry || {};
    const className = `compendium-era-event${inherited ? ' is-persistent' : ''}`;
    const colourVar = annotations?.COLOUR_VARIABLES?.event || '--event-colour';
    const colour = String(event?.colour || '');
    if (geometry.type === 'point' && Array.isArray(geometry.coordinates)
        && geometry.coordinates.length >= 2) {
      return annotations.pointMarkup(
        geometry.coordinates[0], geometry.coordinates[1], {
          className, colourVar, colour, radius: 5.5, title: told(event, 'title'),
        }, project);
    }
    if ((geometry.type === 'line' || geometry.type === 'area')
        && Array.isArray(geometry.coordinates)
        && geometry.coordinates.length >= 2) {
      return annotations.pathMarkup(geometry.coordinates, {
        line: className, colourVar, colour,
        title: told(event, 'title'), closed: geometry.type === 'area',
      }, project);
    }
    return '';
  }

  function mapMarkup(eras, index, {annotations, projection} = {}) {
    if (!annotations) return '';
    const marks = eraEvents(eras, index)
      .map(row => eventMarkup(row.event, projection, annotations, row.inherited))
      .join('');
    return `<svg class="compendium-era-marks" viewBox="0 0 ${PLATE_WIDTH} ${PLATE_HEIGHT}" preserveAspectRatio="none" aria-hidden="true" focusable="false">${marks}</svg>`;
  }

  /* The saved world-map views of the current day, in the catalogue's own
     group order; an unavailable or addressless view is not a map to read. */
  function mapGroups(views, groups) {
    const byGroup = new Map();
    const order = [];
    (Array.isArray(groups) ? groups : []).forEach(group => {
      const id = String(group?.id || '');
      if (!id || byGroup.has(id)) return;
      byGroup.set(id, []);
      order.push({id, title: String(group?.title || id),
        description: String(group?.description || '')});
    });
    (Array.isArray(views) ? views : []).forEach(view => {
      if (!view || view.available === false || !view.url) return;
      const id = String(view.group || '');
      if (!byGroup.has(id)) {
        byGroup.set(id, []);
        order.push({id, title: id, description: ''});
      }
      byGroup.get(id).push(view);
    });
    return order
      .map(group => ({...group, views: byGroup.get(group.id)}))
      .filter(group => group.views.length);
  }

  /* The base sheet a Chronicle era is read on: the saved choice when it is
     still available, else the realm sheet, the relief, or the first sheet. */
  function baseView(views) {
    const selectable = (Array.isArray(views) ? views : []).filter(view =>
      view && view.available !== false && view.url
      && (view.layout || 'world-map') === 'world-map');
    return selectable.find(view => view.id === 'style_realms')
      || selectable.find(view => view.id === 'relief')
      || selectable[0] || null;
  }

  function chosenBaseView(views, baseMapView) {
    const selectable = (Array.isArray(views) ? views : []).filter(view =>
      view && view.available !== false && view.url
      && (view.layout || 'world-map') === 'world-map');
    return selectable.find(view => view.id === baseMapView) || baseView(selectable);
  }

  function withCaption(url) {
    const text = String(url || '');
    if (!text) return '';
    return `${text}${text.includes('?') ? '&' : '?'}caption=0`;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const host = context.host || (() => null);
    const fetcher = context.fetch;
    const storage = context.storage === undefined
      ? (typeof globalThis !== 'undefined' ? globalThis.localStorage : null)
      : context.storage;
    const escapeHtml = context.escapeHtml || esc;
    const views = context.views || (() => state.mapCatalog || []);
    const groups = context.groups || (() => state.mapCatalogGroups || []);
    const mapViewUrl = context.mapViewUrl || (view => view?.url || '');
    const thumbnailUrl = context.thumbnailUrl || (() => '');
    const keyColours = context.keyColours || (() => []);
    const openMapView = context.openMapView || (() => {});
    const openChronicleEra = context.openChronicleEra || (() => {});
    const announce = context.announce || (() => {});
    const annotations = context.annotations
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapAnnotations : null);
    const projection = context.projection
      || (typeof globalThis !== 'undefined' ? globalThis.AtlasMapProjection : null);
    let loaded = null;

    const activeWorld = () => String(state.activeWorldId || '');

    function historic(world) {
      if (!world || !fetcher) return null;
      if (loaded?.worldId === world) return loaded;
      const ticket = {worldId: world, data: null, error: null, pending: null};
      loaded = ticket;
      ticket.pending = Promise.resolve()
        .then(() => fetcher(`/api/worlds/${encodeURIComponent(world)}/historical-map`))
        .then(async response => {
          const body = await response.json().catch(() => ({}));
          if (!response.ok) throw new Error(body.error || t('Could not load historical map'));
          ticket.data = body;
          return body;
        })
        .catch(error => {
          ticket.error = error;
          return null;
        })
        .finally(() => {
          ticket.pending = null;
          if (loaded === ticket && activeWorld() === world) paintContent();
        });
      return ticket;
    }

    function erasData(world) {
      if (state.historicalMapData?.worldId === world) return state.historicalMapData;
      return historic(world)?.data || null;
    }

    function toggleMarkup(mode) {
      const choice = (value, label) => `<label class="compendium-era-choice">
          <input type="radio" data-tip="Choose whether to browse present-day or historical maps." name="compendium-maps-era" value="${value}"${value === mode ? ' checked' : ''}>
          <span>${escapeHtml(t(label))}</span>
        </label>`;
      return `<fieldset class="compendium-era-toggle">
          <legend class="sr-only">${escapeHtml(t('Read the world by era'))}</legend>
          ${choice('current', 'Current day')}
          ${choice('past', 'Past eras')}
        </fieldset>`;
    }

    function mapCard(view) {
      const title = t(view.title || view.id || '');
      const description = String(view.description || '');
      const thumb = thumbnailUrl(view);
      const colours = keyColours(view).filter(colour => /^#[0-9a-f]{3,8}$/i.test(colour));
      const picture = thumb
        ? `<img src="${escapeHtml(thumb)}" alt="${escapeHtml(t('Map of {name}', {name: title}))}" loading="lazy">`
        : `<span class="compendium-map-colours" aria-hidden="true">${colours.map(colour =>
          `<i style="background:${escapeHtml(colour)}"></i>`).join('')}</span>`;
      return `<li><article class="compendium-map-card">
          <div class="compendium-map-picture">${picture}</div>
          <div class="compendium-map-copy">
            <h3>${escapeHtml(title)}</h3>
            ${description ? `<p>${escapeHtml(t(description))}</p>` : ''}
            <button type="button" class="btn btn-ghost btn-sm" data-compendium-map-view="${escapeHtml(view.id)}">${escapeHtml(t('Show on map'))}</button>
          </div>
        </article></li>`;
    }

    function currentMarkup() {
      const list = mapGroups(views(), groups());
      if (!list.length) {
        return `<p class="compendium-maps-note">${escapeHtml(t('This world has no maps to show yet.'))}</p>`;
      }
      return `<p class="compendium-maps-note">${escapeHtml(t('The world, as built.'))}</p>
        <div class="compendium-map-groups">${list.map(group => `<section class="compendium-map-group">
            <h2>${escapeHtml(t(group.title))}</h2>
            ${group.description ? `<p class="compendium-maps-note">${escapeHtml(t(group.description))}</p>` : ''}
            <ul class="compendium-map-grid">${group.views.map(mapCard).join('')}</ul>
          </section>`).join('')}</div>`;
    }

    function eraMarkup(eras, index, data) {
      const era = eras[index];
      const title = era.title ? (calendar()?.eraTitle?.(era.title) ?? era.title) : '';
      const own = (Array.isArray(era.events) ? era.events : []);
      const types = new Map((data?.event_types || []).map(row =>
        [String(row.id), String(row.label || row.id)]));
      const view = chosenBaseView(views(), data?.base_map_view);
      const url = view ? withCaption(mapViewUrl(view)) : '';
      const projectionId = view?.projection?.id || 'equirectangular';
      const project = annotations?.plateProjector?.(projectionId, projection)
        || annotations?.projectWorld;
      const map = url ? `<figure class="compendium-era-map">
          <div class="chronicle-map compendium-era-map-frame">
            <img src="${escapeHtml(url)}" alt="${escapeHtml(t('Map of {name}', {name: title || t('Era')}))}">
            ${mapMarkup(eras, index, {annotations, projection: project})}
          </div>
          <figcaption>${escapeHtml(t('Map of {name}', {name: title || t('Era')}))}</figcaption>
        </figure>` : '';
      const events = own.length
        ? `<ul class="compendium-era-events">${own.map(event => {
          const type = types.get(String(event.type || ''));
          const when = [eventDate(event, era), type ? t(type) : ''].filter(Boolean).join(' · ');
          return `<li><strong>${escapeHtml(told(event, 'title'))}</strong>${when ? ` <span class="compendium-era-event-line">${escapeHtml(when)}</span>` : ''}</li>`;
        }).join('')}</ul>`
        : `<p class="compendium-maps-note">${escapeHtml(t('No events in this era.'))}</p>`;
      return `<section class="compendium-era-section" data-era-id="${escapeHtml(era.id || '')}">
          <header class="compendium-era-head">
            <h2>${escapeHtml(title || t('Era'))}</h2>
            <p class="compendium-maps-note">${escapeHtml(eraDate(era))}${era.summary ? ` · ${escapeHtml(told(era, 'summary'))}` : ''}</p>
            <button type="button" class="btn btn-ghost btn-sm" data-compendium-era-open="${escapeHtml(era.id || '')}">${escapeHtml(t('Open in Chronicle'))}</button>
          </header>
          ${map}
          ${events}
        </section>`;
    }

    function pastMarkup(world) {
      const data = erasData(world);
      if (!data) {
        const ticket = historic(world);
        if (ticket?.error) {
          return `<p class="compendium-maps-note" role="alert">${escapeHtml(ticket.error.message || t('Could not load historical map'))}</p>
            <button type="button" class="btn btn-ghost btn-sm" data-compendium-maps-retry="true">${escapeHtml(t('Retry'))}</button>`;
        }
        return `<p class="compendium-maps-note" role="status">${escapeHtml(t('Reading authored historical eras…'))}</p>`;
      }
      const eras = orderedEras(data);
      if (!eras.length) {
        return `<p class="compendium-maps-note">${escapeHtml(t('No historical eras yet'))}</p>`;
      }
      return `<p class="compendium-maps-note">${escapeHtml(t('The world, as built.'))}</p>
        ${data.draft ? `<p class="compendium-maps-note">${escapeHtml(t('Suggested entries stay out of your canon until you accept them.'))}</p>` : ''}
        <div class="compendium-era-list">${eras.map((_era, index) =>
          eraMarkup(eras, index, data)).join('')}</div>`;
    }

    function paintContent() {
      const target = host();
      if (!target) return;
      const content = target.querySelector?.('#compendium-maps-content');
      if (!content) return;
      const world = activeWorld();
      const mode = modeFor(world, storage);
      content.removeAttribute?.('aria-busy');
      content.innerHTML = mode === 'past' ? pastMarkup(world) : currentMarkup();
      if (mode === 'past' && !erasData(world)) content.setAttribute?.('aria-busy', 'true');
      bindContent(content);
    }

    function bindContent(content) {
      content.querySelectorAll?.('[data-compendium-map-view]').forEach(button => {
        button.addEventListener('click', () => {
          const viewId = button.getAttribute('data-compendium-map-view');
          if (!viewId) return;
          try {
            openMapView(viewId);
          } catch (error) {
            announce('failed', t('Could not open the map'), String(error?.message || error), '');
          }
        });
      });
      content.querySelectorAll?.('[data-compendium-era-open]').forEach(button => {
        button.addEventListener('click', () => {
          const eraId = button.getAttribute('data-compendium-era-open');
          if (!eraId) return;
          Promise.resolve(openChronicleEra(eraId)).catch(error => {
            announce('failed', t('Could not open the Chronicle'), String(error?.message || error), '');
          });
        });
      });
      content.querySelectorAll?.('[data-compendium-maps-retry]').forEach(button => {
        button.addEventListener('click', () => {
          loaded = null;
          paintContent();
        });
      });
    }

    function render() {
      const target = host();
      if (!target) return;
      const world = activeWorld();
      if (!world) {
        target.innerHTML = `<section class="compendium-maps-page">
            <h1>${escapeHtml(t('Maps'))}</h1>
            <p class="compendium-maps-note">${escapeHtml(t('Open a world to read its maps.'))}</p>
          </section>`;
        return;
      }
      const mode = modeFor(world, storage);
      target.innerHTML = `<section class="compendium-maps-page">
          <header class="compendium-maps-head">
            <h1>${escapeHtml(t('Maps'))}</h1>
            <p class="compendium-maps-note">${escapeHtml(t('The world as built, or its past eras from the Chronicle.'))}</p>
          </header>
          ${toggleMarkup(mode)}
          <div id="compendium-maps-content" class="compendium-maps-content" role="region" aria-label="${escapeHtml(t('Maps'))}"></div>
        </section>`;
      const toggle = target.querySelector?.('.compendium-era-toggle');
      toggle?.querySelectorAll?.('input[name="compendium-maps-era"]').forEach(input => {
        input.addEventListener('change', () => {
          if (!input.checked) return;
          rememberMode(activeWorld(), input.value, storage);
          paintContent();
        });
      });
      paintContent();
    }

    return {render, init: () => {}, dispose: () => { loaded = null; }};
  }

  return {create, MODE_KEY, MODES, normalMode, readModes, modeFor, rememberMode,
    orderedEras, eraEvents, eventMarkup, mapMarkup, mapGroups, baseView, chosenBaseView};
}));
