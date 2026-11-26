/* Measure's instruments: what the ground along a finished measurement is
   like, and what can be seen from it. Three readings of the saved world
   (studio_routes/map_measurements.py):

   - Profile: the height, rock, rivers and water under the line, as a
     cross-section chart in a dialog, downloadable as SVG, PNG or PDF.
   - Cutaway block: the ground under the line (or a closed shape's box)
     as a block diagram, drawn by cutaway-block.js.
   - Sight: what a tower on the measurement's first point, or on any
     point clicked after Viewshed at a click, sees over the planet's curve,
     drawn on the map as the ground in view.
   - Beacons: whether a tower on each point sees the next, drawn as green
     and red links, with a relay site offered where a link is blocked.

   map-measurement.js owns the measurement and its overlay; this module is
   handed the selected measurement and returns its own layer's markup. */
(function attachAtlasMeasureTools(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMeasureTools = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function measureToolsModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const MAX_TOWER_M = 2000;

  /* A route as the query the reads take: "lat,lon;lat,lon". */
  function pathQuery(points) {
    return (points || []).map(point => `${Number(point.lat).toFixed(5)},${Number(point.lon).toFixed(5)}`).join(';');
  }

  function create(context = {}) {
    const doc = context.document || globalThis.document;
    const request = context.fetch || globalThis.fetch?.bind(globalThis);
    const worldId = context.worldId || (() => null);
    const redraw = context.redraw || (() => {});
    const formatDistance = context.formatDistance || (km => `${Math.round(km)} km`);
    const formatArea = context.formatArea || (km2 => `${Math.round(km2)} km²`);
    const formatHeight = context.formatHeight || (m => `${deviceNumber(Math.round(m))} m`);
    let dialog = null;
    let profile = null;      // {item, reading, exaggeration}
    let sight = null;        // the viewshed read for the selected measurement
    let beacons = null;      // the beacon chain read for it
    let forId = null;
    let busy = 0;
    let cutaway = null;      // the Cutaway block dialog (cutaway-block.js)
    // A viewshed read at a clicked point belongs to no measurement.
    const AT_POINT = 'clicked point';

    const url = (path, query) => `/api/worlds/${encodeURIComponent(worldId())}/${path}?${query}`;

    function status(text) {
      // A map of its own (a disc's: continent-measure.js) says it on its card.
      if (typeof context.status === 'function') { context.status(text || ''); return; }
      const line = doc?.getElementById?.('map-measure-instrument-status');
      if (line) line.textContent = text || '';
    }

    function towerHeight() {
      const input = doc?.getElementById?.('map-measure-tower');
      const value = Number(input?.value);
      if (!Number.isFinite(value)) return 30;
      return Math.max(0, Math.min(MAX_TOWER_M, value));
    }

    function refraction() {
      return Boolean(doc?.getElementById?.('map-measure-refraction')?.checked);
    }

    async function read(path, query) {
      const response = await request(url(path, query));
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        const said = body.i18n?.error && globalThis.AtlasInterfaceLanguage?.say?.(body.i18n.error, body.error);
        throw new Error(said || body.error || t('The ground could not be read'));
      }
      return body;
    }

    /* A new selection, a new world, or the tool put away: the drawn
       readings belonged to the measurement they were read for. */
    function select(item) {
      const id = item?.id || null;
      // A clicked point's viewshed stays until a measurement is chosen.
      if (id === forId || (!id && forId === AT_POINT)) return;
      forId = id;
      if (sight || beacons) { sight = null; beacons = null; redraw(); }
      status('');
    }

    function clear() {
      forId = null;
      sight = null;
      beacons = null;
      status('');
      if (dialog?.open) dialog.close();
      cutaway?.close();
    }

    function cutawayBlock() {
      if (!cutaway && globalThis.AtlasCutawayBlock) {
        cutaway = globalThis.AtlasCutawayBlock.create({
          document: doc, fetch: request, worldId, formatDistance, formatHeight,
        });
      }
      return cutaway;
    }

    async function run(kind, item) {
      if (!item || !worldId()) return;
      select(item);
      if (kind === 'profile') { openProfile(item); return; }
      if (kind === 'cutaway') { cutawayBlock()?.open(item); return; }
      const ticket = ++busy;
      status(t('Reading the ground…'));
      try {
        const refract = refraction() ? '&refraction=1' : '';
        if (kind === 'sight') {
          const start = item.points[0];
          const found = await read('viewshed',
            `lat=${start.lat}&lon=${start.lon}&height_m=${towerHeight()}${refract}`);
          if (ticket !== busy) return;
          sight = found;
          status(t('A {height} tower on the first point sees {area} of ground, the farthest {distance} away.', {
            height: formatHeight(found.tower_m), area: formatArea(found.area_km2),
            distance: formatDistance(found.farthest_seen_km)}));
        } else if (kind === 'beacons') {
          const found = await read('beacon-chain',
            `path=${encodeURIComponent(pathQuery(item.points))}&height_m=${towerHeight()}${refract}`);
          if (ticket !== busy) return;
          beacons = found;
          const relays = found.links.filter(link => link.relay).length;
          status(found.blocked
            ? t('{seen} of {links} beacon links are in sight; {blocked} blocked, {relays} with a relay site marked.', {
              seen: found.seen, links: found.links.length, blocked: found.blocked, relays})
            : t('Every beacon sees the next: {links} links in sight.', {links: found.links.length}));
        }
        redraw();
      } catch (error) {
        if (ticket === busy) status(error.message);
      }
    }

    /* What a tower at any point of the map sees: the Viewshed at a click
       button arms the next click on the map (map-measurement.js). */
    async function sightAt(point) {
      if (!point || !worldId()) return;
      forId = AT_POINT;
      beacons = null;
      const ticket = ++busy;
      status(t('Reading the ground…'));
      try {
        const refract = refraction() ? '&refraction=1' : '';
        const found = await read('viewshed', `lat=${Number(point.lat).toFixed(5)}&lon=${
          Number(point.lon).toFixed(5)}&height_m=${towerHeight()}${refract}`);
        if (ticket !== busy) return;
        sight = found;
        status(t('A {height} tower here sees {area} of ground, the farthest {distance} away.', {
          height: formatHeight(found.tower_m), area: formatArea(found.area_km2),
          distance: formatDistance(found.farthest_seen_km)}));
        redraw();
      } catch (error) {
        if (ticket === busy) status(error.message);
      }
    }

    function prompt(text) { status(text ? t(text) : ''); }

    function hideReadings() {
      sight = null;
      beacons = null;
      status('');
      redraw();
    }

    // --- the map layer ---------------------------------------------------

    /* The readings in plate units: ``project(lat, lon)`` is the measure
       overlay's own projection, so they follow every lens and turn. */
    function overlayMarkup(project) {
      if (!project) return '';
      const at = point => {
        const projected = project(point[0], point[1]);
        return projected ? `${projected.x.toFixed(2)},${projected.y.toFixed(2)}` : null;
      };
      let markup = '';
      if (sight?.wedges?.length) {
        markup += '<g class="instrument-sight">' + sight.wedges.map(wedge => {
          const corners = wedge.map(at);
          // A wedge across the map's seam would be drawn the long way round.
          if (corners.some(value => !value)) return '';
          const lons = wedge.map(point => point[1]);
          if (Math.max(...lons) - Math.min(...lons) > 180) return '';
          return `<polygon points="${corners.join(' ')}"></polygon>`;
        }).join('') + '</g>';
        const eye = at([sight.lat, sight.lon]);
        if (eye) {
          const [x, y] = eye.split(',');
          markup += `<g class="instrument-tower" transform="translate(${x} ${y})"><g class="plate-mark">`
            + '<path d="M-4 6h8L2-5h-4Z"></path><circle cy="-7" r="2.4"></circle></g></g>';
        }
      }
      if (beacons?.links?.length) {
        const towers = beacons.towers;
        markup += '<g class="instrument-beacons">';
        for (const link of beacons.links) {
          const a = at([towers[link.from].lat, towers[link.from].lon]);
          const b = at([towers[link.to].lat, towers[link.to].lon]);
          if (!a || !b) continue;
          const [x1, y1] = a.split(','); const [x2, y2] = b.split(',');
          markup += `<line class="instrument-link ${link.seen ? 'is-seen' : 'is-blocked'}" `
            + `x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"><title>${escape(link.seen
              ? t('In sight, {clearance} clear', {clearance: formatHeight(link.clearance_m)})
              : t('Blocked by ground {height} high', {height: formatHeight(link.blocked_at.ground_m)}))}</title></line>`;
          if (!link.seen && link.blocked_at) {
            const block = at([link.blocked_at.lat, link.blocked_at.lon]);
            if (block) {
              const [x, y] = block.split(',');
              markup += `<g class="instrument-block" transform="translate(${x} ${y})"><g class="plate-mark">`
                + '<path d="M-4-4 4 4M4-4-4 4"></path></g></g>';
            }
          }
          if (link.relay) {
            const relay = at([link.relay.lat, link.relay.lon]);
            if (relay) {
              const [x, y] = relay.split(',');
              markup += `<g class="instrument-relay" transform="translate(${x} ${y})"><g class="plate-mark">`
                + `<circle r="5"></circle><path d="M0-3v6M-3 0h6"></path><title>${escape(t('Relay site: {height} ground sees both towers', {
                  height: formatHeight(link.relay.ground_m)}))}</title></g></g>`;
            }
          }
        }
        markup += '</g>';
      }
      return markup;
    }

    // --- the profile dialog --------------------------------------------

    function buildDialog() {
      if (dialog?.isConnected) return dialog;
      dialog = doc.createElement('dialog');
      dialog.id = 'terrain-profile';
      dialog.className = 'terrain-profile';
      dialog.setAttribute('aria-labelledby', 'terrain-profile-title');
      dialog.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Measure">${escape(t('Measure'))}</span>
          <h2 id="terrain-profile-title"></h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Elevation profile'))}" data-i18n-attrs="aria-label">&times;</button></div>
        <div class="terrain-profile-body">
          <dl id="terrain-profile-facts" class="terrain-profile-facts"></dl>
          <div class="terrain-profile-chart"><img id="terrain-profile-image" alt=""></div>
          <p id="terrain-profile-rivers" class="terrain-profile-note"></p>
        </div>
        <div class="terrain-profile-foot">
          <label><span data-i18n="Vertical exaggeration">${escape(t('Vertical exaggeration'))}</span>
            <select id="terrain-profile-exaggeration"></select></label>
          <button type="button" class="btn btn-ghost btn-sm" data-profile-file="svg" data-i18n="Download SVG">${escape(t('Download SVG'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-profile-file="png" data-i18n="Download PNG">${escape(t('Download PNG'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-profile-file="pdf" data-i18n="Download PDF">${escape(t('Download PDF'))}</button>
          <span id="terrain-profile-status" class="terrain-profile-note" role="status"></span>
        </div>`;
      doc.body.appendChild(dialog);
      dialog.addEventListener('click', event => {
        if (event.target.closest?.('[data-panel-close]')) { dialog.close(); return; }
        const file = event.target.closest?.('[data-profile-file]');
        if (file) download(file.dataset.profileFile);
      });
      dialog.querySelector('#terrain-profile-exaggeration').addEventListener('change', event => {
        if (!profile) return;
        profile.exaggeration = Number(event.target.value);
        showChart();
      });
      return dialog;
    }

    function chartQuery(fmt) {
      return `path=${encodeURIComponent(pathQuery(profile.item.points))}&format=${fmt}`
        + `&exaggeration=${profile.exaggeration}&lang=${encodeURIComponent(language())}`
        + `&title=${encodeURIComponent(profile.item.name || '')}`;
    }

    function showChart() {
      const image = dialog.querySelector('#terrain-profile-image');
      image.src = url('terrain-profile', chartQuery('svg'));
      image.alt = t('Elevation profile of {name}', {name: profile.item.name || ''});
    }

    function fact(label, value) {
      return `<div><dt>${escape(label)}</dt><dd>${escape(value)}</dd></div>`;
    }

    async function openProfile(item) {
      buildDialog();
      const ticket = ++busy;
      profile = {item, reading: null, exaggeration: 10};
      dialog.querySelector('#terrain-profile-title').textContent = item.name || t('Elevation profile');
      dialog.querySelector('#terrain-profile-facts').innerHTML = '';
      dialog.querySelector('#terrain-profile-rivers').textContent = '';
      dialog.querySelector('#terrain-profile-image').removeAttribute('src');
      const line = dialog.querySelector('#terrain-profile-status');
      line.textContent = t('Reading the ground…');
      if (!dialog.open) dialog.showModal?.();
      try {
        const reading = await read('terrain-profile', `path=${encodeURIComponent(pathQuery(item.points))}`);
        if (ticket !== busy) return;
        profile.reading = reading;
        profile.exaggeration = reading.suggested_exaggeration;
        const summary = reading.summary;
        const facts = [
          fact(t('Length'), formatDistance(reading.length_km)),
          fact(t('Climb'), formatHeight(summary.ascent_m)),
          fact(t('Descent'), formatHeight(summary.descent_m)),
          summary.highest ? fact(t('Highest ground'), formatHeight(summary.highest.m)) : '',
          summary.deepest ? fact(t('Deepest water'), formatHeight(summary.deepest.m)) : '',
          fact(t('Steepest grade'), `${summary.steepest_percent}%`),
          fact(t('Over land'), formatDistance(summary.land_km)),
          fact(t('Over water'), formatDistance(summary.water_km)),
          fact(t('Rivers crossed'), String(summary.rivers_crossed)),
        ];
        dialog.querySelector('#terrain-profile-facts').innerHTML = facts.join('');
        const widths = reading.rivers.map(river => river.width_m).filter(Number.isFinite);
        dialog.querySelector('#terrain-profile-rivers').textContent = widths.length
          ? t('The widest river crossed is about {width} m across at bankfull.', {width: deviceNumber(Math.round(Math.max(...widths)))})
          : '';
        const select = dialog.querySelector('#terrain-profile-exaggeration');
        select.innerHTML = reading.exaggerations.map(value =>
          `<option value="${value}"${value === profile.exaggeration ? ' selected' : ''}>×${value}</option>`).join('');
        showChart();
        line.textContent = t('Rock is read from the saved geology; the layers below the surface are drawn schematically.');
      } catch (error) {
        if (ticket === busy) line.textContent = error.message;
      }
    }

    async function download(fmt) {
      if (!profile?.reading) return;
      const line = dialog.querySelector('#terrain-profile-status');
      line.textContent = t('Preparing the download…');
      try {
        const response = await request(url('terrain-profile', chartQuery(fmt)));
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.error || t('The download could not be made'));
        }
        const Helpers = globalThis.AtlasHelpers;
        const stem = Helpers.safeFilename(profile.item.name || 'Profile');
        Helpers.saveBlob(await response.blob(), `${stem}-profile.${fmt}`, {document: doc});
        line.textContent = t('Downloaded.');
      } catch (error) { line.textContent = error.message; }
    }

    return Object.freeze({
      run, select, clear, hideReadings, overlayMarkup, sightAt, prompt,
      hasReadings: () => Boolean(sight || beacons),
      /* The viewshed read, for a map that draws it itself. */
      sightReading: () => sight,
    });
  }

  return { create, pathQuery, MAX_TOWER_M };
}));
