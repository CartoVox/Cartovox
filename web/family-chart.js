/* Character pages share one explorable family chart across Write and the Compendium. */
(() => {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  const ns = 'http://www.w3.org/2000/svg';
  function el(tag, attrs = {}, text = '') {
    const node = document.createElementNS(ns, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    node.textContent = text;
    return node;
  }

  function openChart(trigger) {
    const {world, ring, familyChart} = trigger.dataset;
    const url = '/api/worlds/' + encodeURIComponent(world);
    let root = familyChart, up = 2, down = 2, data, request, zoom = 1, drag;
    const dialog = document.createElement('dialog');
    dialog.className = 'family-chart';
    dialog.setAttribute('aria-labelledby', 'family-chart-title');
    dialog.innerHTML = '<header><h2 id="family-chart-title"></h2><button type="button" class="btn btn-ghost"></button></header>'
      + '<div class="family-chart-tools"></div><div class="family-chart-stage" tabindex="0"><svg></svg></div>'
      + '<p class="family-chart-status" role="status"></p>';
    const heading = dialog.querySelector('h2'), close = dialog.querySelector('button');
    const tools = dialog.querySelector('.family-chart-tools'), stage = dialog.querySelector('.family-chart-stage');
    const svg = stage.querySelector('svg'), status = dialog.querySelector('[role=status]');
    heading.textContent = t('Family tree');
    stage.setAttribute('aria-label', t('Family tree'));
    close.textContent = close.title = t('Close');
    close.onclick = () => dialog.close();
    function button(key, fn, symbol) {
      const btn = document.createElement('button');
      btn.className = 'btn btn-ghost btn-sm';
      btn.type = 'button';
      btn.title = btn.ariaLabel = t(key);
      btn.textContent = symbol || t(key);
      btn.onclick = fn;
      tools.append(btn);
      return btn;
    }
    const older = button('Show more ancestors', () => load(root, up + 1, down));
    const younger = button('Show more descendants', () => load(root, up, down + 1));
    button('Zoom out', () => scale(zoom / 1.25), '−');
    button('Zoom in', () => scale(zoom * 1.25), '+');
    button('Fit tree', () => { if (data) scale(Math.min(stage.clientWidth / data.width, stage.clientHeight / data.height, 1)); });
    const edition = document.createElement('label'), safe = document.createElement('input');
    safe.type = 'checkbox';
    safe.title = t('Hide secret relations in the chart and its exports.');
    edition.append(safe, ' ', t('Player-safe edition'));
    tools.append(edition);
    const downloads = document.createElement('div');
    downloads.className = 'family-chart-downloads';
    close.before(downloads);
    const exports = [];
    for (const [key, fmt, print] of [['Download PNG', 'png'], ['Download PDF', 'pdf'], ['Print / PDF', 'pdf', true]]) {
      const link = document.createElement('a');
      link.className = 'btn btn-ghost btn-sm';
      link.textContent = link.title = t(key);
      if (print) { link.target = '_blank'; link.rel = 'noopener'; }
      else link.download = 'family-tree.' + fmt;
      downloads.append(link);
      exports.push({link, fmt});
    }
    safe.onchange = () => {
      svg.replaceChildren();
      data = null;
      for (const {link} of exports) link.removeAttribute('href');
      load(root, up, down);
    };
    const hint = t('Drag the background to pan. Select a person to centre their tree.');
    function locate(x, y) {
      stage.scrollLeft = x * zoom - stage.clientWidth / 2;
      stage.scrollTop = y * zoom - stage.clientHeight / 2;
    }
    function scale(value, clientX, clientY) {
      if (!data) return;
      const box = svg.getBoundingClientRect(), stageBox = stage.getBoundingClientRect();
      const px = clientX ?? (stageBox.left + stage.clientWidth / 2);
      const py = clientY ?? (stageBox.top + stage.clientHeight / 2);
      const x = (px - box.left) / zoom, y = (py - box.top) / zoom;
      zoom = Math.min(4, Math.max(Math.min(0.25, stage.clientWidth / data.width, stage.clientHeight / data.height), value));
      svg.style.width = data.width * zoom + 'px';
      svg.style.height = data.height * zoom + 'px';
      const resized = svg.getBoundingClientRect();
      stage.scrollBy(x * zoom + resized.left - px, y * zoom + resized.top - py);
    }
    function draw() {
      const {width, height, card_width: w, card_height: h, nodes, edges} = data;
      svg.replaceChildren();
      svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
      const people = new Map(nodes.map(n => [n.id, n]));
      for (const edge of edges) {
        const [start, bend1, bend2, end] = edge.curve;
        const link = el('path', {d: `M${start} C${bend1} ${bend2} ${end}`,
          class: 'family-chart-line', 'data-kind': edge.kind, 'stroke-dasharray': edge.dashes.join(' ') || 'none'});
        const relation = edge.status === 'illegitimate' ? t('Illegitimate') : t(edge.kind === 'spouse' ? 'Spouse' : 'Parent');
        link.append(el('title', {}, edge.label || relation));
        svg.append(link);
      }
      nodes.forEach((n, i) => {
        const card = el('g', {class: 'family-chart-card', role: 'button', tabindex: '0',
          'data-family-person': n.id, transform: `translate(${n.x} ${n.y})`, 'aria-label': n.name});
        if (n.id === root) card.setAttribute('aria-current', 'true');
        card.append(el('title', {}, n.name), el('rect', {width: w, height: h, rx: 6}));
        card.append(el('circle', {cx: 25, cy: h/2, r: 18}));
        const initials = n.name.trim().split(/\s+/u).map(s => [...s][0]);
        card.append(el('text', {x: 25, y: h/2+5, 'text-anchor': 'middle', class: 'family-initials'},
          initials.length > 1 ? initials[0] + initials.at(-1) : initials[0]));
        if (n.portrait) {
          const href = url + '/file/' + n.portrait.split('/').map(encodeURIComponent).join('/') + (ring ? '?ring=' + encodeURIComponent(ring) : '');
          const image = el('image', {x: 7, y: h/2-18, width: 36, height: 36, href, preserveAspectRatio: 'xMidYMid slice'});
          image.addEventListener('error', () => image.remove());
          card.append(image);
        }
        const clip = el('clipPath', {id: 'family-name-' + i});
        clip.append(el('rect', {x: 49, y: 4, width: w-56, height: h-8}));
        const caption = el('g', {'clip-path': `url(#family-name-${i})`});
        const line = [n.born, n.died].filter(Boolean).join(' – ') || n.house || '';
        caption.append(el('text', {x: 50, y: line ? 28 : 37}, n.name));
        if (line) caption.append(el('text', {x: 50, y: 47, class: 'family-chart-detail'}, line));
        card.append(clip, caption);
        card.onclick = () => { if (n.id !== root) load(n.id, 2, 2); };
        card.onkeydown = event => {
          if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); card.onclick(); }
        };
        svg.append(card);
      });
      scale(zoom);
      const person = people.get(root);
      locate(person.x + w/2, person.y + h/2);
      heading.textContent = t('Family tree') + ' · ' + person.name;
      older.disabled = !data.more_up;
      younger.disabled = !data.more_down;
      status.textContent = hint;
    }
    async function load(person, ancestors, descendants) {
      request?.abort();
      request = new AbortController();
      const signal = request.signal;
      status.textContent = t('Loading…');
      const query = new URLSearchParams({person, up: ancestors, down: descendants});
      if (ring) query.set('ring', ring);
      if (safe.checked) query.set('player', '1');
      try {
        const response = await fetch(url + '/family-tree?' + query, {signal});
        if (!response.ok) throw Error(response.status);
        const chart = await response.json();
        if (signal.aborted) return;
        root = person; up = ancestors; down = descendants; data = chart;
        draw();
        for (const {link, fmt} of exports) {
          query.set('format', fmt);
          link.href = url + '/family-tree?' + query;
        }
      } catch (e) {
        if (!signal.aborted) status.textContent = t('The family tree could not be read.');
      }
    }
    stage.addEventListener('wheel', e => {
      if (e.ctrlKey || e.metaKey) { e.preventDefault(); scale(zoom * (e.deltaY < 0 ? 1.12 : 1/1.12), e.clientX, e.clientY); }
    }, {passive: false});
    stage.onpointerdown = e => {
      if (e.button !== 0 || e.target.closest('[data-family-person]')) return;
      drag = {x: e.clientX, y: e.clientY, left: stage.scrollLeft, top: stage.scrollTop};
      stage.setPointerCapture(e.pointerId);
    };
    stage.onpointermove = e => {
      if (drag) stage.scrollTo(drag.left + drag.x - e.clientX, drag.top + drag.y - e.clientY);
    };
    stage.onlostpointercapture = () => { drag = null; };
    dialog.addEventListener('close', () => { request?.abort(); dialog.remove(); trigger.focus(); }, {once: true});
    document.body.append(dialog);
    dialog.showModal();
    load(root, up, down);
  }
  document.addEventListener('click', event => {
    const trigger = event.target.closest?.('[data-family-chart]');
    if (trigger && !document.querySelector('.family-chart[open]')) openChart(trigger);
  });
})();
