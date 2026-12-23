'use strict';
(() => {
  const data = globalThis.cartovoxMap;
  const node = id => document.getElementById(id);
  const map = node('map');
  const canvas = node('tiles');
  const word = key => data.ui[key] || key;
  const posed = document.createElement('span');
  const images = new Map();
  let layer = data.defaultLayer, scale = 1, cx = .5, cy = .5, drag = null, chosen = null;

  document.documentElement.lang = data.language;
  document.title = data.title;
  node('title').textContent = data.title;
  document.querySelectorAll('[data-word]').forEach(el => { el.textContent = word(el.dataset.word); });
  for (const [id, label] of [['map', 'World map'], ['zoom-in', 'Zoom in'], ['zoom-out', 'Zoom out']]) {
    node(id).setAttribute('aria-label', word(label));
  }
  for (const item of data.layers) {
    node('layer').add(new Option(item.name, item.id, false, item.id === layer));
  }
  function legend() {
    const current = data.layers.find(row => row.id === layer);
    node('legend').textContent = current.legend + (data.fog ? ' · ' + word('Covered by campaign fog') : '');
    const swatches = node('swatches');
    swatches.replaceChildren();
    for (const row of current.swatches || []) {
      const item = document.createElement('li');
      const chip = posed.cloneNode();
      chip.style.backgroundColor = row.colour;
      item.append(chip, row.label);
      swatches.append(item);
    }
  }

  // Where a place stands on the map, as fractions of it.
  const placed = place => place.at || [(place.lon + 180) / 360, (90 - place.lat) / 180];
  function transform() {
    // A region's map keeps its own shape and is fitted whole into the page.
    const shape = data.levels ? data.levels[data.maxLevel].width / data.levels[data.maxLevel].height : 2;
    const width = scale * (data.levels ? Math.min(map.clientWidth, map.clientHeight * shape) : map.clientWidth);
    const height = width / shape;
    return {width, height, left: map.clientWidth / 2 - cx * width, top: map.clientHeight / 2 - cy * height};
  }
  const limit = (value, low, high) => Math.max(low, Math.min(high, value));
  function paint() {
    const {width, height, left, top} = transform();
    if (!width) return;
    const longer = data.levels ? Math.max(width, height) : width / 2;
    const level = limit(Math.ceil(Math.log2(longer * (window.devicePixelRatio || 1) / data.tileSize)), 0, data.maxLevel);
    const sheet = data.levels?.[level];
    const columns = sheet ? sheet.columns : 2 ** (level + 1), rows = sheet ? sheet.rows : 2 ** level;
    const span = sheet ? width * data.tileSize / sheet.width : width / columns;
    const keep = new Set();
    for (let y = Math.max(0, Math.floor(-top / span)); y < Math.min(rows, Math.ceil((map.clientHeight - top) / span)); y++) {
      for (let x = Math.max(0, Math.floor(-left / span)); x < Math.min(columns, Math.ceil((map.clientWidth - left) / span)); x++) {
        const key = `${layer}/${level}/${x}/${y}.${data.suffix}`;
        keep.add(key);
        let image = images.get(key);
        if (!image) {
          image = document.createElement('img');
          image.alt = '';
          image.draggable = false;
          image.src = 'tiles/' + key;
          images.set(key, image);
          canvas.append(image);
        }
        const x0 = Math.round(left + x * span), x1 = Math.round(left + Math.min(width, (x + 1) * span));
        const y0 = Math.round(top + y * span), y1 = Math.round(top + Math.min(height, (y + 1) * span));
        Object.assign(image.style, {left: x0 + 'px', top: y0 + 'px',
          width: (x1 - x0) + 'px', height: (y1 - y0) + 'px'});
      }
    }
    for (const [key, image] of images) if (!keep.has(key)) {
      image.remove();
      images.delete(key);
    }
    const pin = node('pin');
    const valid = Number.isFinite(chosen?.lon) && Number.isFinite(chosen?.lat);
    pin.hidden = !valid;
    if (valid) {
      pin.style.left = left + placed(chosen)[0] * width + 'px';
      pin.style.top = top + placed(chosen)[1] * height + 'px';
      pin.textContent = chosen.name;
    }
  }

  function pan(dx, dy) {
    const {width, height} = transform();
    const room = data.levels ? [Math.min(.5, map.clientWidth / 2 / width), Math.min(.5, map.clientHeight / 2 / height)]
      : [.5 / scale, .5 / scale];
    cx = limit(cx + dx / width, room[0], 1 - room[0]);
    cy = limit(cy + dy / height, room[1], 1 - room[1]);
    paint();
  }
  function zoom(factor, x = map.clientWidth / 2, y = map.clientHeight / 2) {
    const old = transform();
    scale = limit(scale * factor, 1, 2 ** (data.maxLevel + 2));
    const current = transform();
    cx = (x - old.left) / old.width - (x - map.clientWidth / 2) / current.width;
    cy = (y - old.top) / old.height - (y - map.clientHeight / 2) / current.height;
    pan(0, 0);
  }

  function showOnMap(place) {
    scale = Math.max(3, scale);
    [cx, cy] = placed(place);
    pan(0, 0);
    map.focus({preventScroll: true});
    map.scrollIntoView({block: 'nearest', inline: 'nearest'});
  }

  function select(index) {
    chosen = data.places[index];
    if (!chosen) return;
    location.hash = 'place-' + index;
    const panel = node('place');
    const heading = document.createElement('h3');
    heading.textContent = chosen.name;
    const note = document.createElement('p');
    note.textContent = [chosen.kind_label, chosen.subtitle].filter(Boolean).join(' · ');
    panel.replaceChildren(heading, note);
    if (chosen.description) {
      const prose = document.createElement('p');
      prose.className = 'place-prose';
      prose.textContent = chosen.description;
      panel.append(prose);
    }
    if (Number.isFinite(chosen.lat) && Number.isFinite(chosen.lon)) {
      const coords = document.createElement('p');
      coords.textContent = chosen.lat.toFixed(2) + '°, ' + chosen.lon.toFixed(2) + '°';
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = word('Show on map');
      button.onclick = () => showOnMap(data.places[index]);
      panel.append(coords, button);
    }
    panel.hidden = false;
    pan(0, 0);
  }

  function search() {
    const query = node('search').value.trim().toLocaleLowerCase();
    const list = node('places');
    list.replaceChildren();
    for (const [index, place] of data.places.entries()) {
      if (!(place.search || place.name).toLocaleLowerCase().includes(query)) continue;
      const item = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = place.name;
      button.onclick = () => select(index);
      item.append(button);
      list.append(item);
    }
    if (!list.children.length) {
      const empty = document.createElement('li');
      empty.textContent = word('No matching places.');
      list.append(empty);
    }
  }

  for (const event of data.timeline) {
    const item = document.createElement('li');
    item.textContent = [event.date, event.title, event.context].filter(Boolean).join(' · ');
    node('timeline').append(item);
  }
  if (!data.timeline.length) node('timeline').replaceWith(Object.assign(document.createElement('p'),
    {textContent: word('No events to show.')}));
  function openHash() {
    const match = /^#place-(\d+)$/.exec(location.hash);
    if (match && data.places[Number(match[1])] !== chosen) select(Number(match[1]));
  }
  node('search').addEventListener('input', search);
  node('layer').addEventListener('change', event => { layer = event.target.value; legend(); paint(); });
  node('zoom-in').onclick = () => zoom(1.5);
  node('zoom-out').onclick = () => zoom(1 / 1.5);
  node('fit').onclick = () => { scale = 1; cx = cy = .5; paint(); };
  node('pin').onclick = () => node('place').scrollIntoView({block: 'nearest'});
  map.addEventListener('wheel', event => {
    if (event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const box = map.getBoundingClientRect();
    zoom(event.deltaY < 0 ? 1.2 : 1 / 1.2, event.clientX - box.left, event.clientY - box.top);
  }, {passive: false});
  map.addEventListener('pointerdown', event => {
    if (event.target.closest('button') || event.button !== 0 || drag) return;
    drag = {id: event.pointerId, x: event.clientX, y: event.clientY};
    map.setPointerCapture(event.pointerId);
  });
  map.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId) return;
    pan(drag.x - event.clientX, drag.y - event.clientY);
    drag.x = event.clientX;
    drag.y = event.clientY;
  });
  map.addEventListener('lostpointercapture', () => { drag = null; });
  map.addEventListener('keydown', event => {
    const motion = {ArrowLeft: [-40, 0], ArrowRight: [40, 0], ArrowUp: [0, -40], ArrowDown: [0, 40]}[event.key];
    if (event.target !== map) return;
    if (motion) pan(...motion);
    else if (event.key === '+' || event.key === '=') zoom(1.5);
    else if (event.key === '-') zoom(1 / 1.5);
    else return;
    event.preventDefault();
  });
  window.addEventListener('hashchange', openHash);
  window.addEventListener('resize', paint);
  const colorPreference = window.matchMedia('(prefers-color-scheme: dark)');
  const appearance = node('appearance');
  function applyAppearance() {
    document.documentElement.dataset.mapTheme = appearance.value === 'system'
      ? (colorPreference.matches ? 'atlas-dark' : 'atlas-light')
      : appearance.value;
  }
  colorPreference.addEventListener('change', applyAppearance);
  appearance.addEventListener('change', applyAppearance);
  applyAppearance();
  node('map-legend').open = !window.matchMedia('(max-width: 760px)').matches;
  legend();
  search();
  openHash();
  paint();
})();
