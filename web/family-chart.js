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

  const statusLabels = {
    married: 'Married', betrothed: 'Betrothed', lover: 'Lover', consort: 'Consort', widowed: 'Widowed',
    divorced: 'Divorced', birth: 'Born to', adopted: 'Adopted', fostered: 'Fostered',
    illegitimate: 'Illegitimate', sibling: 'Sibling',
  };
  const statuses = {
    parent: ['birth', 'adopted', 'fostered', 'illegitimate'],
    spouse: ['married', 'betrothed', 'lover', 'consort', 'widowed', 'divorced'],
    sibling: ['sibling'],
  };
  function label(value) {
    return Object.hasOwn(statusLabels, value) ? t(statusLabels[value]) : value;
  }
  globalThis.AtlasFamilyChart = {label};

  function accessibleAction(node, action) {
    node.onclick = action;
    node.onkeydown = event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); action(); }
    };
  }

  function openChart(trigger) {
    const {world, ring, familyChart} = trigger.dataset;
    const url = '/api/worlds/' + encodeURIComponent(world);
    let root = familyChart, up = 2, down = 2, data, request, zoom = 1, drag;
    const history = [];
    let saving = false, changed = false, moved = false;
    /* Choices in the relation dialog stay on this computer, by world, until
       the relation is saved or the dialog is cleared. */
    const UNSAVED = 'cartovox:family-unsaved';
    function kept() {
      try { return JSON.parse(globalThis.localStorage?.getItem(UNSAVED) || '{}') || {}; } catch (_error) { return {}; }
    }
    function keep(key, row) {
      const all = kept();
      all[world] = {...all[world]};
      if (row) all[world][key] = row; else delete all[world][key];
      if (!Object.keys(all[world] || {}).length) delete all[world];
      try { globalThis.localStorage?.setItem(UNSAVED, JSON.stringify(all)); } catch (_error) { /* It stays in the form. */ }
    }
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
    const undo = button('Undo', () => {
      if (history.length) save({operation: 'undo', undo: history.at(-1).token});
    });
    undo.title = t('Undo the last change to the family and its character pages.');
    undo.disabled = true;
    const reload = button('Reload', () => load(root, up, down));
    reload.hidden = true;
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
      else link.download = `${t('family-tree')}.${fmt}`;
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
    const editHint = t('Use + to add a relative, drag one card onto another to link them, or select a line to edit it.');

    async function save(change, editor, focusId) {
      if (saving || !data?.revision || safe.checked) return;
      saving = true;
      const feedback = editor?.querySelector('[role=status]') || status;
      const revision = data.revision;
      const endpoint = url + '/family-tree';
      feedback.textContent = t('Saving…');
      dialog.inert = true;
      if (editor) editor.inert = true;
      try {
        const response = await fetch(endpoint, {method: 'PATCH', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...change, revision, ring})});
        const result = await response.json();
        if (response.status === 409) {
          history.length = 0;
          undo.disabled = true;
          editor?.close();
          reload.hidden = false;
          status.textContent = t('The family changed elsewhere. Reload the tree before editing.');
          reload.focus();
          return;
        }
        if (!response.ok) {
          feedback.textContent = globalThis.AtlasInterfaceLanguage?.say?.(result.i18n?.error, result.error) || result.error;
          return;
        }
        changed = true;
        if (editor?.dataset.draft) keep(editor.dataset.draft, null);
        if (editor) editor.dataset.saved = '1';
        editor?.close();
        let target = result.ids?.[focusId] || root;
        if (change.operation === 'remove' && (focusId === change.from || focusId === change.to)
            && !Object.hasOwn(result.ids, focusId)) target = Object.values(result.ids)[0] || familyChart;
        if (change.operation === 'undo') {
          target = history.pop().root;
        } else {
          history.push({token: result.undo, root});
        }
        data = null;
        await load(target, up, down);
      } catch {
        feedback.textContent = t('The family could not be saved. Reload the tree and try again.');
        reload.hidden = false;
      } finally {
        saving = false;
        dialog.inert = false;
        if (editor) editor.inert = false;
      }
    }

    function edit(person, other, edge) {
      if (saving || !data?.revision || safe.checked) return;
      const editor = document.createElement('dialog');
      editor.className = 'family-editor';
      editor.setAttribute('aria-labelledby', 'family-edit-title');
      editor.innerHTML = '<form><h3 id="family-edit-title"></h3><p class="family-pair"></p>'
        + '<div class="family-edit-fields"></div><p role="status"></p><div class="family-actions"></div></form>';
      const form = editor.querySelector('form'), fields = form.querySelector('.family-edit-fields');
      const actions = form.querySelector('.family-actions');
      form.querySelector('h3').textContent = edge ? t('Edit relationship') : t('Add relationship');
      form.querySelector('.family-pair').textContent = other ? person.name + ' → ' + other.name : person.name;
      function field(tag, key, name) {
        const wrap = document.createElement('label'), input = document.createElement(tag);
        input.name = name;
        input.title = t(key);
        wrap.append(t(key), input);
        fields.append(wrap);
        return input;
      }
      function action(key, fn, primary = false) {
        const btn = document.createElement('button');
        btn.className = primary ? 'btn btn-primary' : 'btn btn-ghost';
        btn.textContent = btn.title = t(key);
        btn.type = fn ? 'button' : 'submit';
        if (fn) btn.onclick = fn;
        actions.append(btn);
        return btn;
      }
      const role = field('select', 'Relationship', 'kind');
      const choices = other ? ['Parent of', 'Partner of', 'Child of', 'Sibling of']
        : ['+ Parent', '+ Partner', '+ Child', '+ Sibling'];
      ['parent', 'spouse', 'child', 'sibling'].forEach((key, i) => role.add(new Option(t(choices[i]), key)));
      if (edge) { role.value = edge.kind; role.disabled = true; }
      let search, results;
      if (!other) {
        search = field('input', 'Find a character or type a new name', 'search');
        search.type = 'search';
        search.autocomplete = 'off';
        results = field('select', 'Character', 'person');
        results.size = 4;
        results.required = true;
        search.oninput = () => {
          const query = search.value.trim().toLocaleLowerCase();
          results.replaceChildren();
          const matches = data.characters.filter(n => n.id !== person.id && [n.name, n.id, ...n.aliases]
            .some(name => name.toLocaleLowerCase().includes(query)));
          for (const n of matches) results.add(new Option(n.name === n.id ? n.name : n.name + ' · ' + n.id, n.id));
          if (query && !matches.some(n => n.name.toLocaleLowerCase() === query)) {
            const create = new Option(t('Create “{name}”', {name: search.value.trim()}), '');
            create.dataset.create = 'true';
            results.add(create);
          }
          results.selectedIndex = results.options.length ? 0 : -1;
        };
        search.oninput();
      }
      const kind = () => role.value === 'child' ? 'parent' : role.value;
      const statusInput = field('select', 'Relationship type', 'status');
      const custom = field('input', 'Custom', 'custom');
      custom.maxLength = 80;
      statusInput.onchange = () => {
        custom.required = statusInput.value === '';
        custom.parentElement.hidden = !custom.required;
      };
      role.onchange = () => {
        const options = statuses[kind()];
        statusInput.replaceChildren();
        for (const key of options) statusInput.add(new Option(label(key), key));
        if (kind() !== 'sibling') statusInput.add(new Option(t('Custom'), ''));
        statusInput.parentElement.hidden = kind() === 'sibling';
        if (edge?.status && !options.includes(edge.status)) {
          custom.value = edge.status;
          statusInput.value = '';
        } else if (edge?.status) statusInput.value = edge.status;
        statusInput.onchange();
      };
      role.onchange();
      const secret = field('input', 'Secret', 'secret');
      secret.type = 'checkbox';
      secret.checked = Boolean(edge?.secret);
      secret.title = t('Hide secret relations in the chart and its exports.');
      const draftId = [person.id, other?.id || '', edge ? edge.kind : 'new'].join('|');
      editor.dataset.draft = draftId;
      function snapshot() {
        return {kind: role.value, search: search?.value || '', person: results?.value || '',
          status: statusInput.value, custom: custom.value, secret: secret.checked};
      }
      function restore(row) {
        if (!row) return;
        if (!edge && row.kind) { role.value = row.kind; role.onchange(); }
        if (search) { search.value = row.search || ''; search.oninput(); }
        if (results && row.person) results.value = row.person;
        if (row.status !== undefined) statusInput.value = row.status;
        custom.value = row.custom || '';
        statusInput.onchange();
        secret.checked = Boolean(row.secret);
      }
      restore(kept()[world]?.[draftId]);
      form.addEventListener('input', () => keep(draftId, snapshot()));
      form.addEventListener('change', () => keep(draftId, snapshot()));
      if (edge) action('Remove relationship', () => save({operation: 'remove', from: edge.from,
        to: edge.to, kind: edge.kind}, editor, root));
      action('Cancel', () => { keep(draftId, null); editor.dataset.cleared = '1'; editor.close(); });
      action('Save', null, true);
      form.onsubmit = event => {
        event.preventDefault();
        const create = results?.selectedOptions[0]?.dataset.create;
        const target = other?.id ?? (create ? null : results.value);
        const reverse = other ? role.value === 'child' : role.value === 'parent';
        const [from, to] = reverse ? [target, person.id] : [person.id, target];
        save({operation: edge ? 'change' : 'add', from, to, kind: kind(), secret: secret.checked,
          status: statusInput.value || custom.value.trim(), ...(create ? {name: search.value.trim()} : {})},
          editor, edge ? root : person.id);
      };
      editor.oncancel = event => { if (saving) event.preventDefault(); };
      editor.onclose = () => {
        if (editor.dataset.cleared !== '1' && editor.dataset.saved !== '1') keep(draftId, snapshot());
        editor.remove();
      };
      document.body.append(editor);
      editor.showModal();
      (edge ? statusInput : search || role).focus();
    }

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
    function fitCaption(text, width) {
      if (text.getComputedTextLength() <= width) return;
      const letters = Array.from(text.textContent);
      let start = 0, end = letters.length;
      while (start + 1 < end) {
        const mid = Math.floor((start + end) / 2);
        text.textContent = letters.slice(0, mid).join('') + '…';
        if (text.getComputedTextLength() <= width) start = mid;
        else end = mid;
      }
      text.textContent = letters.slice(0, start).join('') + '…';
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
        const relation = label(edge.status || statuses[edge.kind][0]);
        const source = people.get(edge.from), target = people.get(edge.to);
        const description = [source.name, relation, target.name, edge.secret ? t('Secret') : ''].filter(Boolean).join(' · ');
        const group = el('g', {class: 'family-edge', 'aria-label': description});
        group.append(el('title', {}, relation), link);
        const show = () => {
          status.textContent = description;
        };
        const hide = () => {
          if (reload.hidden) status.textContent = safe.checked ? hint : editHint;
        };
        group.onpointerenter = group.onfocus = show;
        group.onpointerleave = group.onblur = hide;
        if (!safe.checked) {
          group.setAttribute('tabindex', '0');
          group.setAttribute('role', 'button');
          group.dataset.familyLink = edge.kind;
          // Stay clear of the central crossing between two siblings and their parents.
          const fraction = edge.kind === 'parent' ? 0.33 : 0.5;
          const rest = 1 - fraction;
          const point = axis => rest**3 * start[axis] + 3 * rest**2 * fraction * bend1[axis]
            + 3 * rest * fraction**2 * bend2[axis] + fraction**3 * end[axis];
          group.append(el('path', {d: link.getAttribute('d'), class: 'family-edge-hit'}),
            el('circle', {cx: point(0), cy: point(1), r: 5, class: 'family-edge-handle'}));
          accessibleAction(group, () => edit(source, target, edge));
        }
        svg.append(group);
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
        clip.append(el('rect', {x: 49, y: 4, width: w-(safe.checked ? 56 : 82), height: h-8}));
        const caption = el('g', {'clip-path': `url(#family-name-${i})`});
        const line = [n.born, n.died].filter(Boolean).join(' – ') || n.house || '';
        caption.append(el('text', {x: 50, y: line ? 28 : 37}, n.name));
        if (line) caption.append(el('text', {x: 50, y: 47, class: 'family-chart-detail'}, line));
        card.append(clip, caption);
        accessibleAction(card, () => { if (!moved && n.id !== root) load(n.id, 2, 2); });
        svg.append(card);
        for (const text of caption.children) fitCaption(text, w - (safe.checked ? 56 : 82));
        if (!safe.checked) {
          const title = t('Add a relative to {name}', {name: n.name});
          const add = el('g', {class: 'family-add', role: 'button', tabindex: '0', 'aria-label': title,
            'data-family-add': n.id, transform: `translate(${n.x+w-17} ${n.y+h/2})`});
          add.append(el('title', {}, title), el('circle', {r: 12}),
            el('text', {'text-anchor': 'middle', y: 5}, '+'));
          accessibleAction(add, () => edit(n));
          svg.append(add);
        }
      });
      scale(zoom);
      const person = people.get(root);
      locate(person.x + w/2, person.y + h/2);
      heading.textContent = t('Family tree') + ' · ' + person.name;
      older.disabled = !data.more_up;
      younger.disabled = !data.more_down;
      undo.disabled = !history.length || safe.checked;
      reload.hidden = true;
      status.textContent = safe.checked ? hint : editHint;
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
        if (!signal.aborted) {
          status.textContent = t('The family tree could not be read.');
          reload.hidden = false;
        }
      }
    }
    stage.addEventListener('wheel', e => {
      if (e.ctrlKey || e.metaKey) { e.preventDefault(); scale(zoom * (e.deltaY < 0 ? 1.12 : 1/1.12), e.clientX, e.clientY); }
    }, {passive: false});
    stage.onpointerdown = e => {
      moved = false;
      if (e.button !== 0 || e.target.closest('.family-add, .family-edge')) return;
      const card = e.target.closest('[data-family-person]');
      if (card && safe.checked) return;
      drag = {x: e.clientX, y: e.clientY, left: stage.scrollLeft, top: stage.scrollTop, card};
      if (!card) stage.setPointerCapture(e.pointerId);
    };
    stage.onpointermove = e => {
      if (!drag) return;
      if (!(e.buttons & 1)) { resetDrag(); return; }
      if (!drag.card) {
        stage.scrollTo(drag.left + drag.x - e.clientX, drag.top + drag.y - e.clientY);
        return;
      }
      if (!moved && Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 5) return;
      moved = true;
      stage.setPointerCapture(e.pointerId);
      drag.card.classList.add('is-source');
      const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-family-person]');
      drag.target?.classList.remove('is-target');
      drag.target = target === drag.card ? null : target;
      drag.target?.classList.add('is-target');
    };
    function resetDrag() {
      drag?.target?.classList.remove('is-target');
      drag?.card?.classList.remove('is-source');
      drag = null;
    }
    stage.onpointerup = () => {
      const id = drag?.card?.dataset.familyPerson, other = drag?.target?.dataset.familyPerson;
      resetDrag();
      if (id && other) edit(data.nodes.find(n => n.id === id), data.nodes.find(n => n.id === other));
      setTimeout(() => { moved = false; }, 0);
    };
    stage.onlostpointercapture = stage.onpointercancel = resetDrag;
    dialog.oncancel = e => { if (saving) e.preventDefault(); };
    dialog.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        e.stopPropagation();
        if (!undo.disabled) undo.click();
      }
    });
    dialog.addEventListener('close', () => {
      request?.abort();
      dialog.remove();
      trigger.focus();
      if (changed) document.dispatchEvent(new CustomEvent('cartovox:dossier-saved', {
        detail: {worldId: world, id: 'characters:' + familyChart, ringId: ring, family: true},
      }));
    }, {once: true});
    document.body.append(dialog);
    dialog.showModal();
    load(root, up, down);
  }
  document.addEventListener('click', event => {
    const trigger = event.target.closest?.('[data-family-chart]');
    if (trigger && !document.querySelector('.family-chart[open]')) openChart(trigger);
  });
})();
