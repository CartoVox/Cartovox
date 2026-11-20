/* Adjustable camera over a saved artwork bundle; never edits the terrain. */
(function (root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasRenderOblique = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const DEFAULTS = Object.freeze({pitch: 58, height: 1, shade: 38});

  function create(context = {}) {
    const {document: doc, state, showOnMap, URL: urls = globalThis.URL} = context;
    const request = context.fetch;
    const node = name => doc.getElementById?.(`oblique-${name}`);
    const remembered = new Map(), listeners = [];
    let active = null, generation = 0, imageUrl = null, busy = false;
    // Keep requests serial even if a dialog closes and reopens during a draw.
    let pending = Promise.resolve();
    // Names lie on the ground unless asked to stand; off is the default.
    const values = () => ({...Object.fromEntries(Object.keys(DEFAULTS).map(
      key => [key, Number(node(key).value)])), upright: Boolean(node('upright')?.checked),
      sky: node('sky')?.value || 'clear'});
    function apply(chosen) {
      for (const key of Object.keys(DEFAULTS)) node(key).value = chosen[key];
      if (node('upright')) node('upright').checked = Boolean(chosen.upright);
      if (node('sky')) node('sky').value = chosen.sky || 'clear';
    }
    const keyFor = (world, entry) => JSON.stringify([world, entry.name]);
    const matches = (session, revision) => active === session && generation === revision
      && state.activeWorldId === session.world && node('dialog').open;
    function listen(target, type, handler) {
      target?.addEventListener(type, handler);
      if (target) listeners.push([target, type, handler]);
    }
    function releaseImage() {
      node('image')?.removeAttribute('src');
      node('download')?.removeAttribute('href');
      if (imageUrl) urls.revokeObjectURL(imageUrl);
      imageUrl = null;
    }
    function sync() {
      const chosen = values();
      node('pitch-value').textContent = `${chosen.pitch}°`;
      node('height-value').textContent = `${chosen.height}×`;
      node('shade-value').textContent = `${chosen.shade}%`;
      if (!active) return;
      remembered.set(keyFor(active.world, active.entry), chosen);
      const stale = JSON.stringify(chosen) !== JSON.stringify(active.drawn);
      node('update').disabled = busy;
      node('map').disabled = busy || stale || !active.report;
      node('download').hidden = busy || stale || !imageUrl;
      if (!busy) node('status').textContent = stale
        ? uiText('Settings changed. Update the preview to see them.') : uiText('Preview is up to date.');
    }
    async function draw() {
      if (!active || busy) return;
      const session = active, revision = generation, chosen = values();
      const current = () => matches(session, revision);
      busy = true; sync();
      node('status').textContent = uiText('Drawing the tilted terrain…');
      node('stage').setAttribute('aria-busy', 'true');
      const work = async () => {
        if (!current()) return;
        const endpoint = `/api/worlds/${encodeURIComponent(session.world)}/render-studio/oblique`;
        const response = await request(`/api/worlds/${encodeURIComponent(session.world)}/render-studio/oblique`, {method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({name: session.entry.name, pitch: chosen.pitch,
            relief: chosen.height * 0.22, shade: 1 - chosen.shade / 100,
            ...(chosen.upright ? {upright_labels: true} : {}),
            ...(chosen.sky && chosen.sky !== 'clear' ? {sky: chosen.sky} : {})})});
        const report = await response.json();
        if (!current()) return;
        if (!response.ok) throw new Error(report.error || uiText('The tilted view could not be drawn.'));
        const image = await request(`${endpoint}?name=${encodeURIComponent(session.entry.name)}&t=${Date.now()}`);
        if (!current()) return;
        if (!image.ok) throw new Error(uiText('The drawing could not be opened.'));
        const blob = await image.blob();
        if (!current()) return;
        releaseImage();
        imageUrl = urls.createObjectURL(blob);
        node('image').src = imageUrl;
        node('image').hidden = false;
        node('empty').hidden = true;
        node('download').href = imageUrl;
        node('download').download = `${session.entry.name}_oblique.png`;
        node('details').textContent = [report.statement, ...(report.notes || [])].join('\n\n');
        session.report = report; session.drawn = chosen;
      };
      const task = pending.then(work);
      pending = task.catch(() => {});
      try {
        await task;
        if (current()) { busy = false; sync(); }
      } catch (error) {
        if (current()) {
          busy = false; sync();
          node('status').textContent = `${error.message} ${uiText('Update preview to retry.')}`;
        }
      } finally {
        if (current()) node('stage').setAttribute('aria-busy', 'false');
      }
    }
    let flightUrl = null;
    let flightVersion = 0;
    const paths = new Map();
    let cursor = {x: 0.5, y: 0.5};

    function clearFlight() {
      flightVersion++;
      if (flightUrl) urls.revokeObjectURL(flightUrl);
      flightUrl = null;
      const img = node('flight-preview');
      if (img) { img.hidden = true; img.removeAttribute('src'); }
    }
    function flightStops() {
      const key = keyFor(active.world, active.entry);
      if (!paths.has(key)) paths.set(key, []);
      return paths.get(key);
    }
    function paintStops() {
      if (!active || !node('flight')?.open) return;
      const points = flightStops();
      node('flight-stops').replaceChildren(...[...points, cursor].map((p, i) => {
        const marker = doc.createElement('i');
        marker.style.left = (p.x * 100) + '%';
        marker.style.top = (p.y * 100) + '%';
        marker.textContent = i === points.length ? '+' : String(i + 1);
        return marker;
      }));
      node('flight-undo').disabled = !points.length;
      node('flight-play').disabled = node('flight-save').disabled = points.length < 2;
      node('flight-status').textContent = uiText('Camera stops: {count}/8', {count: points.length});
    }
    function addStop() {
      const points = flightStops();
      if (points.length === 8) return;
      points.push({...cursor, pitch: values().pitch, zoom: Number(node('flight-zoom').value)});
      clearFlight();
      paintStops();
    }
    async function fly(download) {
      if (!active || flightStops().length < 2) return;
      const session = active;
      const revision = generation;
      clearFlight();
      const version = flightVersion;
      const current = () => matches(session, revision) && flightVersion === version;
      const format = download ? node('flight-format').value : 'webp';
      node('flight-play').disabled = node('flight-save').disabled = true;
      node('flight-status').textContent = uiText('Drawing the tilted terrain…');
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(active.world)}/render-studio/flyover`, {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({name: active.entry.name, points: flightStops(), format}),
        });
        if (!response.ok) {
          const body = await response.json();
          throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error)
            || body.error || uiText('The tilted view could not be drawn.'));
        }
        const blob = await response.blob();
        if (!current()) return;
        flightUrl = urls.createObjectURL(blob);
        if (download) {
          const a = doc.createElement('a');
          a.href = flightUrl; a.download = session.entry.name + '-flyover.' + format; a.click();
        } else {
          node('flight-preview').src = flightUrl;
          node('flight-preview').hidden = false;
        }
        paintStops();
      } catch (error) {
        if (current()) { paintStops(); node('flight-status').textContent = error.message; }
      }
    }
    function initFlight() {
      listen(node('flight'), 'toggle', () => {
        if (!active || !node('flight').open) return;
        node('flight-art').src = `/api/worlds/${encodeURIComponent(active.world)}/render-studio/view?name=${encodeURIComponent(active.entry.name)}`;
        paintStops();
      });
      listen(node('flight-map'), 'click', event => {
        if (!active) return;
        if (event.detail) {
          const r = node('flight-art').getBoundingClientRect();
          if (!r.width || !r.height) return;
          const clamp = x => Math.max(0, Math.min(1, x));
          cursor = {x: clamp((event.clientX-r.left)/r.width), y: clamp((event.clientY-r.top)/r.height)};
        }
        addStop();
      });
      listen(node('flight-map'), 'keydown', event => {
        const delta = {ArrowLeft: [-1,0], ArrowRight: [1,0], ArrowUp: [0,-1], ArrowDown: [0,1]}[event.key];
        if (!delta) return;
        event.preventDefault(); event.stopPropagation();
        cursor = {x: Math.min(1, Math.max(0, cursor.x + delta[0]*0.05)),
                  y: Math.min(1, Math.max(0, cursor.y + delta[1]*0.05))};
        paintStops();
      });
      listen(node('flight-undo'), 'click', () => { flightStops().pop(); clearFlight(); paintStops(); });
      listen(node('flight-play'), 'click', () => fly(false));
      listen(node('flight-save'), 'click', () => fly(true));
    }
    function closed() {
      clearFlight();
      const opener = active?.opener;
      generation += 1; active = null; busy = false; releaseImage();
      if (opener?.isConnected) opener.focus({preventScroll: true});
    }
    function close() { node('dialog').close(); closed(); }
    function open(entry, opener) {
      if (!entry?.tiltable || !state.activeWorldId || !node('dialog')) return;
      generation += 1; releaseImage(); busy = false;
      clearFlight();
      cursor = {x: 0.5, y: 0.5};
      if (node('flight')) node('flight').open = false;
      active = {world: state.activeWorldId, entry, opener};
      apply(remembered.get(keyFor(active.world, entry)) || DEFAULTS);
      node('name').textContent = entry.title || entry.name;
      node('image').hidden = true; node('empty').hidden = false;
      node('details').textContent = '';
      if (!node('dialog').open) node('dialog').showModal();
      node('pitch').focus();
      return draw();
    }
    function init() {
      if (listeners.length || !node('dialog')) return;
      initFlight();
      for (const key of Object.keys(DEFAULTS)) listen(node(key), 'input', sync);
      listen(node('upright'), 'change', sync);
      listen(node('sky'), 'change', sync);
      listen(node('update'), 'click', draw);
      listen(node('reset'), 'click', () => { apply(DEFAULTS); sync(); });
      listen(node('close'), 'click', close);
      listen(node('dialog'), 'close', () => { if (!node('dialog').open) closed(); });
      listen(node('dialog'), 'keydown', event => {
        if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); }
        if (event.key !== 'Tab') return;
        const items = [...node('dialog').querySelectorAll('button:not(:disabled),input,select,a[href],summary')]
          .filter(item => !item.hidden && item.getClientRects().length);
        const first = items[0], last = items[items.length - 1];
        if (event.shiftKey && doc.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && doc.activeElement === last) { event.preventDefault(); first.focus(); }
      });
      listen(node('map'), 'click', () => {
        if (!active?.report || busy || state.activeWorldId !== active.world
            || JSON.stringify(values()) !== JSON.stringify(active.drawn)) return;
        const session = active;
        close();
        showOnMap(session.entry, session.report, session.world);
      });
    }
    function dispose() {
      clearFlight();
      generation += 1; active = null; busy = false; releaseImage();
      node('dialog')?.close();
      for (const [target, type, handler] of listeners.splice(0)) target.removeEventListener(type, handler);
    }
    return Object.freeze({init, open, dispose});
  }
  return {create};
}));
