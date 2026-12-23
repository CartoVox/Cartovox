/* Keyboard exploration belongs to its own control so editors retain their shortcuts. */
(function (root) {
  'use strict';
  const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
  const t = (key, values) => root.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => values?.[name] ?? match);

  function nextCell(point, [dx, dy], width, height, wrap = true) {
    const at = root.AtlasMapGeometry.latLonToGridCell(point.lat, point.lon, width, height);
    const column = wrap ? (at.column + dx + width) % width
      : Math.max(0, Math.min(width - 1, at.column + dx));
    const row = Math.max(0, Math.min(height - 1, at.row + dy));
    return { lat: 90 - (row + 0.5) * 180 / height, lon: (column + 0.5) * 360 / width - 180 };
  }

  function features(entries, kind, visible, compare) {
    return entries.filter(row => Number.isFinite(row.lat) && Number.isFinite(row.lon)
      && row.name && (kind === 'place' ? !['realms', 'rivers'].includes(row.kind) : row.kind === kind)
      && visible(row)).sort((a, b) => compare(a.name, b.name) || a.id.localeCompare(b.id));
  }

  function mount({ document, state, request, currentGeoRect, center, displayUnit, listen, openLocationMenu, openPlace }) {
    const control = document.getElementById('keyboard-map-control');
    if (!control) return () => {};
    const button = document.getElementById('keyboard-map-start');
    const surface = document.getElementById('keyboard-map-surface');
    const reader = document.getElementById('keyboard-map-reading');
    const marker = document.getElementById('keyboard-map-cursor');
    const kind = document.getElementById('keyboard-map-kind');
    const viewport = document.getElementById('map-viewport');
    let point, cell, coordinates, flat, pending, catalogue, activeWorld, mapSubject, currentEntry, currentName;
    let serial = 0;
    let selectedAt = null;
    let pressing = false;

    const local = () => {
      const maps = root.AtlasContinentMaps?.instance;
      return maps?.isOpen() ? maps : null;
    };
    const position = (maps, place) => maps
      ? maps.screenAt(place.lat, place.lon)
      : root.AtlasMapGeometry.latLonToPoint(currentGeoRect(), place.lat, place.lon);

    function repaint() {
      const maps = local();
      const subject = maps?.subjectKey() || 'world';
      const at = point && activeWorld === state.activeWorldId && subject === mapSubject
        && control.open && position(maps, point);
      // Every pan/zoom tick reaches here, even with no keyboard cursor.
      // Reading the viewport then would flush the transform just written.
      if (!at) {
        if (!marker.hidden) marker.hidden = true;
        return;
      }
      const box = viewport.getBoundingClientRect();
      marker.hidden = at.x < box.left || at.x > box.right || at.y < box.top || at.y > box.bottom;
      if (!marker.hidden) {
        marker.style.left = (at.x - box.left) + 'px';
        marker.style.top = (at.y - box.top) + 'px';
        // Its own panel steps aside (map-panel-move.js) rather than hide it.
        const panel = control.getBoundingClientRect();
        if (at.x > panel.left - 12 && at.x < panel.right + 12 && at.y > panel.top - 12 && at.y < panel.bottom + 12) {
          root.AtlasMapPanelMove?.controller?.()?.sync?.();
        }
      }
    }

    function say() {
      if (!cell) return;
      const data = root.AtlasInterfaceLanguage?.sayAll?.(cell) ?? cell;
      const water = data.surface ? data.surface.kind === 'water' : !data.land;
      const elevation = data.surface?.elevation_m ?? data.elevation_m;
      const temperature = data.climate?.temperature_annual_c ?? data.temperature_c;
      const number = new Intl.NumberFormat(document.documentElement.lang || 'en', {maximumFractionDigits: 2});
      const coords = root.AtlasMapGeometry.sheetPointText?.(point)
        || root.AtlasMapGeometry.discPointText?.(point)
        || t('{latitude}°, {longitude}°', {
        latitude: number.format(point.lat), longitude: number.format(point.lon),
      });
      reader.textContent = t('{place}. Terrain: {terrain}. Biome: {biome}. Climate: {climate}. Elevation: {elevation}.', {
        place: [currentName || data.civilization?.settlement?.name || data.surface?.built_island?.name
          || data.natural_region?.name || data.civilization?.realm || data.own_regions?.[0]?.name, coords].filter(Boolean).join(', '),
        terrain: (data.edge || data.surface?.kind === 'void') ? t('The Edge') : data.surface?.water_body ? t(data.surface.water_body)
          : water ? t('Water') : t('Land'),
        biome: data.ecology?.biome || data.biome || data.world_cell?.biome || t('Unavailable'),
        climate: data.climate?.koppen?.name || data.koppen?.name || data.climate?.sea_ice?.name
          || (Number.isFinite(temperature) ? displayUnit('temperature-c', temperature, 1) : t('Unavailable')),
        elevation: Number.isFinite(elevation) ? displayUnit('length-m', elevation, 0) : t('Unavailable'),
      });
      sayOpen();
    }

    function sayOpen() {
      if (selectedAt === serial) {
        reader.textContent = [reader.textContent, t('Press Enter again to open it.')].filter(Boolean).join(' ');
      }
    }

    async function read(maps, place) {
      point = place;
      cell = null;
      const version = ++serial;
      const world = activeWorld;
      pending?.abort();
      pending = new AbortController();
      const options = { signal: pending.signal };
      repaint();
      try {
        const data = maps
          ? await maps.readKeyboardCell(place.lat, place.lon, options)
          : await fetchJson(request, world, 'cell?' + new URLSearchParams({lat: place.lat, lon: place.lon}), options);
        if (version !== serial || world !== state.activeWorldId || !control.open) return;
        if (!data) throw new Error();
        cell = data;
        coordinates = data.coordinates;
        flat = Boolean(data.flat);
        if (Number.isFinite(data.coordinates?.cell_center_latitude) && !currentEntry) {
          point = { lat: data.coordinates.cell_center_latitude, lon: data.coordinates.cell_center_longitude };
        }
        repaint();
        say();
      } catch (error) {
        if (version === serial && world === state.activeWorldId && control.open
            && error.name !== 'AbortError') reader.textContent = t('This map position could not be read.');
      }
    }

    function start() {
      const maps = local();
      const subject = maps?.subjectKey() || 'world';
      if (activeWorld !== state.activeWorldId || subject !== mapSubject) {
        activeWorld = state.activeWorldId;
        mapSubject = subject;
        coordinates = null;
        flat = false;
        point = null;
        cell = null;
        currentEntry = null;
        currentName = null;
        reader.textContent = '';
      }
      if (point) return maps;
      const box = viewport.getBoundingClientRect();
      const x = box.left + box.width / 2;
      const y = box.top + box.height / 2;
      const place = maps
        ? maps.placeAt(x, y)
        : root.AtlasMapGeometry.pointToLatLon(currentGeoRect(), x, y);
      if (activeWorld && (place || !maps)) void read(maps, place || {lat: 0, lon: 0});
      if (!point) reader.textContent = t('This map position could not be read.');
      return maps;
    }

    function step(event) {
      const delta = Object.hasOwn(arrows, event.key) && arrows[event.key];
      if (!delta || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      const maps = start();
      if (!point) return;
      let place;
      if (maps) {
        const at = position(maps, point);
        if (!at) return;
        const distance = Math.max(8, (cell?.cell_km || 0) / (maps.kmPerPixel() || 1));
        place = maps.placeAt(at.x + distance * delta[0], at.y + distance * delta[1]);
      } else {
        const width = coordinates?.grid_width;
        const height = coordinates?.grid_height;
        if (!width || !height) return;
        place = nextCell(point, delta, width, height, !flat);
      }
      if (!place || (point.lat === place.lat && point.lon === place.lon)) {
        reader.textContent = t('Edge of this map.');
        return;
      }
      currentEntry = null;
      currentName = null;
      if (!maps) center(place.lat, place.lon);
      if (maps) maps.panKeyboardPlace(place.lat, place.lon, true);
      void read(maps, place);
    }

    async function jump(direction) {
      const maps = start();
      const world = activeWorld;
      if (!world) return;
      const subject = mapSubject;
      const category = kind.value;
      const version = ++serial;
      pending?.abort();
      if (catalogue?.world !== world) {
        catalogue = { world, answers: fetchJson(request, world, 'gazetteer') };
      }
      try {
        const {entries} = await catalogue.answers;
        if (version !== serial || world !== state.activeWorldId || subject !== (local()?.subjectKey() || 'world')
            || category !== kind.value || !control.open) return;
        const compare = new Intl.Collator(document.documentElement.lang || 'en').compare;
        const rows = features(entries || [], category, row => !maps || maps.keyboardPlaceOnMap(row.lat, row.lon), compare);
        if (!rows.length) {
          reader.textContent = t('No matching names on this map.');
          return;
        }
        const at = rows.findIndex(row => row.id === currentEntry);
        const startIndex = at < 0 && direction < 0 ? 0 : at;
        const target = rows[(startIndex + direction + rows.length) % rows.length];
        currentEntry = target.id;
        currentName = target.name;
        if (maps) maps.panKeyboardPlace(target.lat, target.lon);
        else center(target.lat, target.lon);
        surface.focus({preventScroll: true});
        void read(maps, target);
      } catch {
        if (version !== serial || world !== state.activeWorldId || !control.open) return;
        catalogue = null;
        reader.textContent = t('Map names could not be read.');
      }
    }

    /* Enter (or Space) at the cursor is a click on the map there, so what
       waits for a click on the map -- an atlas frame's corners, a
       measurement's points, a hotspot, the Cataclysm Lab's place -- can be
       done from the keyboard. Whatever the pointer would have hit at that
       spot is clicked. With no tool waiting a click only selects the place,
       so Enter again on the same spot is the double-click that opens it. */
    const toolWaits = () => Boolean(document.querySelector('.map-mode-exit:not([hidden])')
      || state.mapMeasureEnabled || typeof state.mapPickHandler === 'function');
    function press(event) {
      if ((event.key !== 'Enter' && event.key !== ' ') || event.altKey || event.ctrlKey
          || event.metaKey || event.shiftKey) return;
      event.preventDefault();
      const maps = start();
      const at = point && position(maps, point);
      const box = viewport.getBoundingClientRect();
      if (!at || at.x < box.left || at.x > box.right || at.y < box.top || at.y > box.bottom) {
        reader.textContent = t('Move the map cursor onto the map first.');
        return;
      }
      const hit = document.elementFromPoint(at.x, at.y);
      const target = hit && !control.contains(hit) && viewport.contains(hit)
        ? hit : document.getElementById('active-map-img');
      if (!target) return;
      // Every move of the cursor reads its new place, under a new serial.
      const opens = selectedAt === serial;
      const selects = !opens && !toolWaits();
      selectedAt = selects ? serial : null;
      const View = document.defaultView?.MouseEvent || root.MouseEvent;
      // Selecting moves focus to the map or to the mark; the cursor keeps
      // the keyboard, unless what opened took it.
      pressing = true;
      try {
        // A name jumped to opens as itself, not as the road through it.
        if (opens && currentEntry && !maps && openPlace) openPlace(point.lat, point.lon, currentName);
        else if (!opens && target.id === 'continent-canvas') maps?.pressKeyboardPlace?.(at.x, at.y);
        else {
          target.dispatchEvent(new View(opens ? 'dblclick' : 'click', {
            bubbles: true, cancelable: true, view: document.defaultView, clientX: at.x, clientY: at.y,
          }));
        }
      } finally { pressing = false; }
      const now = document.activeElement;
      if (now === document.body || now === viewport || (selects && viewport.contains(now) && !control.contains(now))) {
        surface.focus({ preventScroll: true });
      }
      if (opens) say();
      else sayOpen();
    }

    function hide() {
      delete control.dataset.keyboardRevealed;
      control.open = false;
    }

    /* Escape puts the cursor away and leaves the reader on the map. A tool
       still waiting for its place on the map is put down first. */
    listen(control, 'keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented || !control.open
          || document.querySelector('.map-mode-exit:not([hidden])')) return;
      event.preventDefault();
      event.stopPropagation();
      hide();
      viewport.focus({ preventScroll: true });
    });
    // A renamed place is found, and read, under its new name.
    listen(document, 'cartovox:map-names-changed', () => { catalogue = null; });
    listen(viewport, 'focus', () => {
      if (viewport.matches(':focus-visible')) control.dataset.keyboardRevealed = '';
    });
    listen(viewport, 'keydown', event => {
      // A pointer can leave focus on the viewport. Resume the keyboard path
      // when Tab would next move from the viewport into the disclosure.
      if (event.target === viewport && event.key === 'Tab' && !event.shiftKey) {
        control.dataset.keyboardRevealed = '';
      }
    });
    listen(viewport, 'focusout', event => {
      const from = event.target;
      const to = event.relatedTarget;
      if (!pressing && (from === viewport || control.contains(from))
          && to !== viewport && !control.contains(to) && !to?.closest?.('.map-location-menu, .map-panel-menu')) hide();
    });
    listen(document, 'pointerdown', event => {
      if (!control.contains(event.target)) hide();
    }, true);

    listen(button, 'click', () => surface.focus({preventScroll: true}));
    listen(surface, 'focus', () => { start(); repaint(); });
    listen(surface, 'keydown', step);
    listen(surface, 'keydown', press);
    listen(surface, 'keydown', event => {
      if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return;
      const maps = start();
      const at = point && position(maps, point);
      if (!at) return;
      event.preventDefault();
      event.stopPropagation();
      openLocationMenu?.(point, at, surface);
    });
    listen(document.getElementById('keyboard-map-previous'), 'click', () => { void jump(-1); });
    listen(document.getElementById('keyboard-map-next'), 'click', () => { void jump(1); });
    listen(control, 'toggle', () => {
      if (!control.open) {
        ++serial;
        pending?.abort();
        point = null;
        cell = null;
        currentEntry = null;
        currentName = null;
        reader.textContent = '';
      }
      repaint();
    });
    listen(root, 'resize', repaint);
    listen(document, 'cartovox:map-moved', repaint);
    listen(viewport, 'cartovox:keyboard-map-repaint', repaint);
    listen(root, 'atlas:interface-language-changed', say);
    return repaint;
  }

  async function fetchJson(request, world, path, options) {
    const response = await request(`/api/worlds/${encodeURIComponent(world)}/${path}`, options);
    if (!response.ok) throw new Error();
    return response.json();
  }

  const api = Object.freeze({ mount, nextCell, features });
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasMapKeyboard = api;
}(globalThis));
