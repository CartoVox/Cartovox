/* The web of relations (world/relations_graph.py): realms, peoples,
   characters and imported records as one graph, laid out by a small force
   simulation that always starts from the same places, so the same world
   draws the same web. A node that has a dossier opens it. */
(function attachAtlasRelationsGraph(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRelationsGraph = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function relationsGraphModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const GROUP_COLOURS = {realm: '#e4b85f', culture: '#77caba', character: '#c678d8', imported: '#e57b6f'};
  const EDGE_COLOURS = {people: '#77caba', family: '#c678d8', vassal: '#f0b35a', imported: '#e57b6f', drawn: '#8fb3e8'};
  // The web's files: an Obsidian canvas (JSON Canvas), GraphML for Gephi,
  // a drawing, and the families alone as GEDCOM (world/gedcom.py).
  const EXPORTS = Object.freeze([
    ['canvas', 'Obsidian canvas', 'The web as an Obsidian canvas: a card per name linked to its vault page'],
    ['graphml', 'GraphML', 'The web as GraphML, for Gephi, yEd or Cytoscape'],
    ['svg', 'SVG drawing', 'The whole web drawn as an SVG picture'],
    ['gedcom', 'GEDCOM family tree', 'Every family the character pages name, as a GEDCOM 5.5.1 file for genealogy programs'],
  ]);

  /* Places for every node: a circle to start, then springs along the edges
     and a push between every pair. Deterministic: no random numbers. */
  function layout(nodes, edges, {width = 900, height = 620, rounds = 260} = {}) {
    const n = nodes.length;
    const at = new Map(nodes.map((node, index) => {
      const angle = 2 * Math.PI * index / Math.max(1, n);
      const radius = Math.min(width, height) * 0.38;
      return [node.id, {x: width / 2 + radius * Math.cos(angle), y: height / 2 + radius * Math.sin(angle)}];
    }));
    const links = edges.filter(edge => at.has(edge.from) && at.has(edge.to));
    // Realms of one people are tied to every other: at full strength those
    // springs crushed the people into a knot of unreadable names. A spring
    // is weaker the more ties its ends have.
    const degree = new Map();
    for (const edge of links) {
      degree.set(edge.from, (degree.get(edge.from) || 0) + 1);
      degree.set(edge.to, (degree.get(edge.to) || 0) + 1);
    }
    const ideal = Math.max(40, Math.sqrt(width * height / Math.max(1, n)) * 0.8);
    for (let round = 0; round < rounds; round += 1) {
      const heat = 1 - round / rounds;
      const move = new Map(nodes.map(node => [node.id, {x: 0, y: 0}]));
      for (let i = 0; i < n; i += 1) {
        const a = at.get(nodes[i].id);
        for (let j = i + 1; j < n; j += 1) {
          const b = at.get(nodes[j].id);
          let dx = a.x - b.x, dy = a.y - b.y;
          let d2 = dx * dx + dy * dy;
          if (d2 < 0.01) { dx = 0.1 * (i - j); dy = 0.1; d2 = dx * dx + dy * dy; }
          const push = ideal * ideal / d2;
          move.get(nodes[i].id).x += dx * push * 0.05; move.get(nodes[i].id).y += dy * push * 0.05;
          move.get(nodes[j].id).x -= dx * push * 0.05; move.get(nodes[j].id).y -= dy * push * 0.05;
        }
      }
      for (const edge of links) {
        const a = at.get(edge.from), b = at.get(edge.to);
        const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1;
        const pull = (d - ideal) / d * 0.08 / Math.sqrt(Math.min(degree.get(edge.from), degree.get(edge.to)));
        move.get(edge.from).x += dx * pull; move.get(edge.from).y += dy * pull;
        move.get(edge.to).x -= dx * pull; move.get(edge.to).y -= dy * pull;
      }
      for (const node of nodes) {
        const p = at.get(node.id), m = move.get(node.id);
        const step = Math.hypot(m.x, m.y), cap = 30 * heat + 1;
        const k = step > cap ? cap / step : 1;
        // A gentle pull to the middle keeps separate clusters from being
        // pushed flat against the frame, where their names piled up.
        const side = labelHalf(node, width);
        p.x = Math.max(side, Math.min(width - side, p.x + m.x * k + (width / 2 - p.x) * GRAVITY));
        p.y = Math.max(28, Math.min(height - 16, p.y + m.y * k + (height / 2 - p.y) * GRAVITY));
      }
    }
    return at;
  }

  const GRAVITY = 0.012;

  /* Where each name goes beside its dot: above if it fits, else below,
     right or left, so names in a tight cluster stop printing over each
     other; a name with no free place is drawn faint over its dot (its
     tooltip and the Focus list still say it). Realms are placed first. */
  const LABEL_SPOTS = [
    {dx: 0, dy: -10, anchor: 'middle'}, {dx: 0, dy: 20, anchor: 'middle'},
    {dx: 11, dy: 5, anchor: 'start'}, {dx: -11, dy: 5, anchor: 'end'},
  ];

  function labelSpots(nodes, at, width) {
    const placed = [];
    const out = new Map();
    const order = [...nodes].sort((a, b) => (a.group === 'realm' ? 0 : 1) - (b.group === 'realm' ? 0 : 1));
    for (const node of order) {
      const p = at.get(node.id);
      if (!p) continue;
      const w = 2 * labelHalf(node, width) - 16;
      const boxes = LABEL_SPOTS.map(spot => {
        const left = spot.anchor === 'middle' ? p.x + spot.dx - w / 2 : spot.anchor === 'start' ? p.x + spot.dx : p.x + spot.dx - w;
        return {spot, box: {x0: left, x1: left + w, y0: p.y + spot.dy - 13, y1: p.y + spot.dy + 3}};
      });
      const free = boxes.find(({box}) => box.x0 >= 0 && box.x1 <= width
        && !placed.some(other => box.x0 < other.x1 && other.x0 < box.x1 && box.y0 < other.y1 && other.y0 < box.y1));
      if (free) placed.push(free.box);
      out.set(node.id, free ? free.spot : {...LABEL_SPOTS[0], crowded: true});
    }
    return out;
  }

  /* Half the width a node's name takes, in drawing units: the name is
     centred over its dot, so a dot nearer the frame than this has its name
     cut off ("ion of Vhorkarak" for "Dominion of Vhorkarak"). */
  function labelHalf(node, width) {
    return Math.min(width / 2, 10 + 4.2 * String(node?.name || '').length);
  }

  /* The edges shown: by kind, and friendly ties only when asked (between
     realms of one people they are everywhere). */
  function visibleEdges(edges, shown, friendly) {
    return edges.filter(edge => shown.has(edge.kind) && (friendly || edge.label !== 'Friendly'));
  }

  /* One entry and what it is tied to, up to `steps` ties away. */
  function neighbourhood(edges, focus, steps = 1) {
    const near = new Set([focus]);
    let edge = new Set([focus]);
    for (let step = 0; step < steps; step += 1) {
      const next = new Set();
      for (const row of edges) {
        if (edge.has(row.from) && !near.has(row.to)) next.add(row.to);
        if (edge.has(row.to) && !near.has(row.from)) next.add(row.from);
      }
      next.forEach(id => near.add(id));
      edge = next;
    }
    return near;
  }

  /* The part of the drawing in view after zooming by `factor` about a point
     given as fractions of the view (0..1), kept inside the drawing. */
  function zoomed(view, factor, fx = 0.5, fy = 0.5, bounds = view) {
    const w = Math.min(bounds.w, Math.max(bounds.w / 12, view.w / factor));
    const h = w * view.h / view.w;
    const x = Math.min(bounds.x + bounds.w - w, Math.max(bounds.x, view.x + (view.w - w) * fx));
    const y = Math.min(bounds.y + bounds.h - h, Math.max(bounds.y, view.y + (view.h - h) * fy));
    return {x, y, w, h};
  }

  function create(context) {
    const {document: doc, state, escapeHtml, host, openEntry} = context;
    const request = context.fetch;
    let data = null, loadedFor = null, shown = new Set(['stance', 'vassal', 'people', 'family', 'imported', 'drawn']);
    // Drawing relations: on, a drag from one name to another draws a tie,
    // and `pending` is the tie waiting for its name.
    let drawing = false, pending = null, editNote = '';
    let friendly = false, loading = false;
    // One entry and its neighbours, and the part of the drawing in view.
    let focus = '', steps = 1, view = null, viewFor = '';

    // Read again after any save: the world's stamp changes with it.
    const stamp = () => `${state.activeWorldId}:${state.activeWorldData?.updated_at || ''}`;

    async function load() {
      const world = state.activeWorldId, key = stamp();
      if (!world || loading) return;
      loading = true;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/relations-graph`);
        const body = await response.json();
        if (state.activeWorldId !== world) return;
        data = response.ok ? body : {nodes: [], edges: [], kinds: [], error: body.error};
        loadedFor = key;
      } finally { loading = false; }
      render();
    }

    function render({ repaintDraft = false } = {}) {
      const target = host();
      if (!target) return;
      // A background Compendium refresh must keep both pointer endpoints mounted.
      const moving = target.querySelector('.relations-edge.is-drawing');
      if (!repaintDraft && moving && moving.dataset.world === state.activeWorldId) return;
      if (pending && pending.world !== state.activeWorldId) {
        pending = null;
        drawing = false;
      }
      // Late reads of the open world repaint the Compendium. Leave this
      // actual field mounted while its author is naming a drawn tie.
      if (pending && !repaintDraft && target.querySelector('#relations-pending-label')) return;
      if (!state.activeWorldId) { target.innerHTML = '<p class="side-note" data-i18n="Open a world to see its web of relations.">Open a world to see its web of relations.</p>'; return; }
      if (loadedFor !== stamp() && (!pending || !data)) {
        target.innerHTML = '<p class="side-note" id="relations-graph-status" data-i18n="Reading the web of relations…">Reading the web of relations…</p>';
        load();
        return;
      }
      const every = visibleEdges(data.edges || [], shown, friendly);
      const everyone = new Set(every.flatMap(edge => [edge.from, edge.to]));
      if (focus && !everyone.has(focus)) focus = '';
      const near = focus ? neighbourhood(every, focus, steps) : null;
      const edges = near ? every.filter(edge => near.has(edge.from) && near.has(edge.to)) : every;
      const tied = new Set(edges.flatMap(edge => [edge.from, edge.to]));
      if (focus) tied.add(focus);
      // Every realm is on the web, tied or not (world/relations_graph.py keeps
      // them), so the first tie of a world without any can be drawn.
      const nodes = (data.nodes || []).filter(node => tied.has(node.id) || (!near && node.group === 'realm'));
      const width = 900, height = Math.max(420, Math.min(900, 260 + nodes.length * 6));
      const sheet = {x: 0, y: 0, w: width, h: height};
      const shape = `${[...shown].sort()}|${friendly}|${focus}|${steps}|${nodes.length}`;
      if (!view || viewFor !== shape) { view = sheet; viewFor = shape; }
      const at = layout(nodes, edges, {width, height});
      const spots = labelSpots(nodes, at, width);
      const lines = edges.map(edge => {
        const a = at.get(edge.from), b = at.get(edge.to);
        if (!a || !b) return '';
        const colour = edge.colour || EDGE_COLOURS[edge.kind] || '#b8b2a2';
        return `<line class="relations-edge is-${escapeHtml(edge.kind)}" x1="${a.x.toFixed(1)}" y1="${a.y.toFixed(1)}" x2="${b.x.toFixed(1)}" y2="${b.y.toFixed(1)}"
                  style="--edge:${escapeHtml(colour)}"${edge.directed ? ' marker-end="url(#relations-arrow)"' : ''}><title>${escapeHtml(edge.label)}</title></line>`;
      }).join('');
      const dots = nodes.map(node => {
        const p = at.get(node.id);
        const colour = GROUP_COLOURS[node.group] || '#d8d1bf';
        const open = node.entry ? ` role="button" tabindex="0" data-gazetteer-id="${escapeHtml(node.id)}"` : '';
        const own = ` data-relations-node="${escapeHtml(node.id)}"`;
        const spot = spots.get(node.id) || LABEL_SPOTS[0];
        return `<g class="relations-node${node.entry ? ' is-entry' : ''}${node.id === focus ? ' is-focus' : ''}${spot.crowded && node.id !== focus ? ' is-crowded' : ''}" transform="translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})"${open}${own}
                   aria-label="${escapeHtml(node.name)}, ${escapeHtml(node.kind_label)}" style="--node:${colour}">
                  <circle r="${node.group === 'realm' ? 7 : 5.5}"></circle><text dx="${spot.dx}" dy="${spot.dy}" text-anchor="${spot.anchor}">${escapeHtml(node.name)}</text>
                  <title>${escapeHtml(node.name)} · ${escapeHtml(node.kind_label)}</title></g>`;
      }).join('');
      const names = (data.nodes || []).filter(node => everyone.has(node.id) || node.group === 'realm')
        .sort((a, b) => String(a.name).localeCompare(String(b.name)));
      const focusControl = `<label data-i18n="Focus on">Focus on <select id="relations-focus" aria-label="Focus the web on one name" data-i18n-attrs="aria-label">
          <option value="" data-i18n="Everyone">Everyone</option>${names.map(node => `<option value="${escapeHtml(node.id)}"${node.id === focus ? ' selected' : ''}>${
            escapeHtml(node.name)} · ${escapeHtml(node.kind_label)}</option>`).join('')}</select></label>
        <label data-i18n="Ties away">Ties away <select id="relations-steps" aria-label="How many ties away to show" data-i18n-attrs="aria-label"${focus ? '' : ' disabled'}>
          ${[1, 2, 3].map(n => `<option value="${n}"${n === steps ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
        <span class="relations-zoom" role="group" aria-label="Zoom the web" data-i18n-attrs="aria-label">
          <button type="button" class="btn btn-ghost btn-sm" data-relations-zoom="in" aria-label="Zoom in" data-i18n-attrs="aria-label">+</button>
          <button type="button" class="btn btn-ghost btn-sm" data-relations-zoom="out" aria-label="Zoom out" data-i18n-attrs="aria-label">−</button>
          <button type="button" class="btn btn-ghost btn-sm" data-relations-zoom="reset" data-i18n="Whole web">Whole web</button></span>`;
      const kinds = (data.kinds || []).map(kind =>
        `<label><input type="checkbox" data-relations-kind="${escapeHtml(kind.id)}"${shown.has(kind.id) ? ' checked' : ''}> ${escapeHtml(kind.label)}</label>`).join('');
      target.innerHTML = `
        <section class="relations-view" aria-label="Web of relations" data-i18n-attrs="aria-label">
          <h2 data-i18n="Web of relations">Web of relations</h2>
          <p class="side-note" data-i18n="Realms&#x27; stances and vassals, peoples, families and links between imported notes.">Realms' stances and vassals, peoples, families and links between imported notes.</p>
          <div class="relations-filters">${kinds}
            <label data-i18n="Friendly ties"><input type="checkbox" id="relations-friendly"${friendly ? ' checked' : ''}> Friendly ties</label></div>
          <div class="relations-filters">${focusControl}</div>
          ${nodes.length ? `<svg id="relations-graph" class="relations-graph" viewBox="${view.x.toFixed(1)} ${view.y.toFixed(1)} ${view.w.toFixed(1)} ${view.h.toFixed(1)}" role="group" aria-label="${escapeHtml(t('Web of relations: {names} names, {ties} ties', {names: nodes.length, ties: edges.length}))}">
            <defs><marker id="relations-arrow" viewBox="0 0 10 10" refX="16" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 Z" fill="#b8b2a2"/></marker></defs>${lines}${dots}</svg>`
            : `<p class="side-note" id="relations-graph-status">${escapeHtml(data.error || t('Nothing is tied to anything yet.'))}</p>`}
          <p class="side-note">${escapeHtml(t('{names} names · {ties} ties', {names: nodes.length, ties: edges.length}))}</p>
          ${editorMarkup(names)}
          <div class="relations-filters relations-exports" role="group" aria-label="Export the web" data-i18n-attrs="aria-label">
            <span data-i18n="Export">Export</span>
            ${EXPORTS.map(([format, label, title]) => `<button type="button" class="btn btn-ghost btn-sm" data-relations-export="${format}"
              title="${escapeHtml(title)}" data-i18n="${escapeHtml(label)}" data-i18n-attrs="title">${escapeHtml(label)}</button>`).join('')}
            <label class="btn btn-ghost btn-sm" title="Make character pages from a GEDCOM family file, and fill the empty family fields of pages you have" data-i18n-attrs="title">
              <span data-i18n="Import GEDCOM…">Import GEDCOM…</span><input type="file" id="relations-gedcom-file" accept=".ged,.gedcom,text/plain" hidden></label></div>
          <div id="relations-gedcom-plan"></div>
          <p class="side-note" id="relations-export-status" role="status" aria-live="polite"></p>
        </section>`;
      target.querySelectorAll('[data-relations-export]').forEach(button => button.addEventListener('click',
        () => exportWeb(target, button.dataset.relationsExport)));
      target.querySelector('#relations-gedcom-file')?.addEventListener('change', event => readGedcom(target, event.target));
      target.querySelectorAll('[data-relations-kind]').forEach(box => box.addEventListener('change', () => {
        if (box.checked) shown.add(box.dataset.relationsKind); else shown.delete(box.dataset.relationsKind);
        render({ repaintDraft: true });
      }));
      target.querySelector('#relations-friendly')?.addEventListener('change', event => { friendly = event.target.checked; render({ repaintDraft: true }); });
      target.querySelector('#relations-focus')?.addEventListener('change', event => { focus = event.target.value; render({ repaintDraft: true }); });
      target.querySelector('#relations-steps')?.addEventListener('change', event => { steps = Number(event.target.value) || 1; render({ repaintDraft: true }); });
      const svg = target.querySelector('#relations-graph');
      const show = next => { view = next; svg?.setAttribute('viewBox', `${view.x.toFixed(1)} ${view.y.toFixed(1)} ${view.w.toFixed(1)} ${view.h.toFixed(1)}`); };
      target.querySelectorAll('[data-relations-zoom]').forEach(button => button.addEventListener('click', () => {
        const how = button.dataset.relationsZoom;
        show(how === 'reset' ? sheet : zoomed(view, how === 'in' ? 1.5 : 1 / 1.5, 0.5, 0.5, sheet));
      }));
      // A wheel zooms about the pointer; a drag moves the view.
      svg?.addEventListener('wheel', event => {
        event.preventDefault();
        const box = svg.getBoundingClientRect();
        const fx = (event.clientX - box.left) / (box.width || 1), fy = (event.clientY - box.top) / (box.height || 1);
        show(zoomed(view, event.deltaY < 0 ? 1.25 : 0.8, fx, fy, sheet));
      }, {passive: false});
      let drag = null, tie = null, drew = false;
      svg?.addEventListener('pointerdown', event => {
        const from = event.target.closest?.('.relations-node');
        if (tie) return;
        if (from && drawing) {
          // A tie starts at this name and follows the pointer to the next.
          const start = svgPoint(svg, event);
          const line = doc.createElementNS('http://www.w3.org/2000/svg', 'line');
          line.setAttribute('class', 'relations-edge is-drawing');
          for (const [name, value] of [['x1', start.x], ['y1', start.y], ['x2', start.x], ['y2', start.y]]) line.setAttribute(name, value.toFixed(1));
          line.dataset.world = state.activeWorldId;
          svg.appendChild(line);
          tie = {from: from.dataset.relationsNode, pointerId: event.pointerId, line};
          svg.setPointerCapture?.(event.pointerId);
          event.preventDefault();
          return;
        }
        if (from) return;
        drag = {x: event.clientX, y: event.clientY, view};
        svg.setPointerCapture?.(event.pointerId);
      });
      svg?.addEventListener('pointermove', event => {
        if (tie) {
          if (event.pointerId !== tie.pointerId) return;
          const at = svgPoint(svg, event);
          tie.line.setAttribute('x2', at.x.toFixed(1));
          tie.line.setAttribute('y2', at.y.toFixed(1));
          return;
        }
        if (!drag) return;
        const box = svg.getBoundingClientRect(), scale = drag.view.w / (box.width || 1);
        const x = Math.min(sheet.w - drag.view.w, Math.max(0, drag.view.x - (event.clientX - drag.x) * scale));
        const y = Math.min(sheet.h - drag.view.h, Math.max(0, drag.view.y - (event.clientY - drag.y) * scale));
        show({...drag.view, x, y});
      });
      svg?.addEventListener('pointerup', event => {
        drag = null;
        if (!tie || event.pointerId !== tie.pointerId) return;
        const under = doc.elementFromPoint?.(event.clientX, event.clientY)?.closest?.('.relations-node')
          || event.target.closest?.('.relations-node');
        const to = under?.dataset?.relationsNode;
        const from = tie.from;
        tie.line.remove();
        tie = null;
        if (to && to !== from) {
          drew = true;
          askForTie(from, to);
        } else {
          render();
        }
      });
      svg?.addEventListener('lostpointercapture', event => {
        drag = null;
        if (!tie || event.pointerId !== tie.pointerId) return;
        tie.line.remove();
        tie = null;
        render();
      });
      bindEditor(target);
      target.querySelectorAll('.relations-node[data-gazetteer-id]').forEach(item => {
        const open = () => {
          if (drew) { drew = false; return; }
          if (!drawing) openEntry?.(item.dataset.gazetteerId);
        };
        item.addEventListener('click', open);
        item.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); } });
      });
    }

    /* A point of the pointer in the drawing's own units. */
    function svgPoint(svg, event) {
      const box = svg.getBoundingClientRect();
      const scale = view.w / (box.width || 1);
      return {x: view.x + (event.clientX - box.left) * scale, y: view.y + (event.clientY - box.top) * scale};
    }

    const nodeName = id => (data?.nodes || []).find(node => node.id === id)?.name || id;

    /* Drawing relations: the switch, the tie waiting for its name, a form
       that draws one without a pointer (from, to, kind), and every drawn
       tie with its name to change or the tie to remove. */
    function editorMarkup(names) {
      const choices = names.map(node => `<option value="${escapeHtml(node.id)}">${escapeHtml(node.name)} · ${escapeHtml(node.kind_label)}</option>`).join('');
      const suggestions = (data.suggested_relations || []).map(label => `<option value="${escapeHtml(label)}"></option>`).join('');
      const drawn = (data.edges || []).filter(edge => edge.kind === 'drawn');
      const rows = drawn.map(edge => `<li data-relation-id="${escapeHtml(edge.relation_id)}">
          <span>${escapeHtml(nodeName(edge.from))} → ${escapeHtml(nodeName(edge.to))}</span>
          <input type="text" list="relations-kinds" value="${escapeHtml(edge.label)}" data-relation-label aria-label="${escapeHtml(t('What the tie is'))}">
          <button type="button" class="btn btn-ghost btn-sm" data-relation-retype data-i18n="Rename">${escapeHtml(t('Rename'))}</button>
          <button type="button" class="btn btn-ghost btn-sm danger" data-relation-remove data-i18n="Remove">${escapeHtml(t('Remove'))}</button></li>`).join('');
      const ask = pending ? `<div class="relations-pending" role="group" aria-label="${escapeHtml(t('Name the new tie'))}">
          <span>${escapeHtml(t('{from} → {to}', {from: nodeName(pending.from), to: nodeName(pending.to)}))}</span>
          <input type="text" id="relations-pending-label" list="relations-kinds" value="${escapeHtml(pending.label)}" aria-label="${escapeHtml(t('What the tie is'))}" placeholder="${escapeHtml(t('rival of'))}">
          <button type="button" class="btn btn-primary btn-sm" id="relations-pending-save" data-i18n="Draw the tie">${escapeHtml(t('Draw the tie'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" id="relations-pending-cancel" data-i18n="Cancel">${escapeHtml(t('Cancel'))}</button></div>` : '';
      return `<section class="relations-editor" aria-labelledby="relations-editor-title">
          <h3 id="relations-editor-title" data-i18n="Relations you drew">${escapeHtml(t('Relations you drew'))}</h3>
          <datalist id="relations-kinds">${suggestions}</datalist>
          <div class="relations-filters">
            <button type="button" class="btn btn-ghost btn-sm" id="relations-draw" aria-pressed="${drawing ? 'true' : 'false'}"
              title="${escapeHtml(t('Drag from one name to another to tie them'))}">${escapeHtml(drawing ? t('Stop drawing ties') : t('Draw ties'))}</button>
          </div>
          ${ask}
          <div class="relations-filters relations-add" role="group" aria-label="${escapeHtml(t('Tie two names'))}">
            <label>${escapeHtml(t('From'))} <select id="relations-add-from">${choices}</select></label>
            <label>${escapeHtml(t('To'))} <select id="relations-add-to">${choices}</select></label>
            <label>${escapeHtml(t('Tie'))} <input type="text" id="relations-add-label" list="relations-kinds" placeholder="${escapeHtml(t('rival of'))}"></label>
            <button type="button" class="btn btn-ghost btn-sm" id="relations-add" data-i18n="Add the tie">${escapeHtml(t('Add the tie'))}</button>
          </div>
          ${rows ? `<ul class="relations-drawn">${rows}</ul>` : `<p class="side-note">${escapeHtml(t('No ties drawn yet.'))}</p>`}
          <p class="side-note" id="relations-edit-status" role="status" aria-live="polite">${escapeHtml(editNote)}</p>
        </section>`;
    }

    function askForTie(from, to) {
      pending = {from, to, label: '', world: state.activeWorldId,
        revision: data?.drawn_revision ?? 0};
      render({ repaintDraft: true });
      host()?.querySelector?.('#relations-pending-label')?.focus?.();
    }

    /* One change to the drawn ties, made from the revision this web was
       read at; a refusal (another window drew since) reads the web again. */
    async function changeTie(command, draft = null) {
      const world = state.activeWorldId;
      if (!world || (draft && draft.world !== world)) return false;
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/drawn-relations`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({...command, revision: draft?.revision ?? data?.drawn_revision ?? 0})});
      const body = await response.json().catch(() => ({}));
      if (state.activeWorldId !== world) return false;
      if (draft === pending) pending = null;
      editNote = response.ok ? t('Saved.') : body.error || t('The tie could not be saved');
      reset();
      render({ repaintDraft: true });
      return response.ok;
    }

    function bindEditor(target) {
      target.querySelector('#relations-draw')?.addEventListener('click', () => {
        drawing = !drawing;
        pending = null;
        render();
      });
      const draft = pending;
      const name = target.querySelector('#relations-pending-label');
      name?.addEventListener('input', () => { if (pending === draft) draft.label = name.value; });
      const savePending = () => {
        if (pending === draft) changeTie({action: 'add', from: draft.from, to: draft.to, label: name.value}, draft);
      };
      target.querySelector('#relations-pending-save')?.addEventListener('click', savePending);
      name?.addEventListener('keydown', event => {
        if (event.key !== 'Enter' || event.isComposing) return;
        event.preventDefault();
        savePending();
      });
      target.querySelector('#relations-pending-cancel')?.addEventListener('click', () => {
        if (pending !== draft) return;
        pending = null;
        render();
      });
      target.querySelector('#relations-add')?.addEventListener('click', () => {
        changeTie({action: 'add', from: target.querySelector('#relations-add-from')?.value,
                   to: target.querySelector('#relations-add-to')?.value,
                   label: target.querySelector('#relations-add-label')?.value || ''});
      });
      target.querySelectorAll('.relations-drawn [data-relation-id]').forEach(row => {
        const id = row.dataset.relationId;
        row.querySelector('[data-relation-retype]')?.addEventListener('click', () => {
          changeTie({action: 'retype', id, label: row.querySelector('[data-relation-label]')?.value || ''});
        });
        row.querySelector('[data-relation-remove]')?.addEventListener('click', () => { changeTie({action: 'remove', id}); });
      });
    }

    function say(target, text) {
      const line = target.querySelector('#relations-export-status');
      if (line) line.textContent = text;
    }

    /* A file of the whole web, or the families as GEDCOM, downloaded. */
    async function exportWeb(target, format) {
      const world = state.activeWorldId;
      if (!world) return;
      const url = format === 'gedcom'
        ? `/api/worlds/${encodeURIComponent(world)}/family-tree/gedcom`
        : `/api/worlds/${encodeURIComponent(world)}/relations-graph/file?format=${encodeURIComponent(format)}`;
      say(target, t('Preparing the download…'));
      try {
        const response = await request(url);
        if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || t('The download could not be made'));
        const Helpers = globalThis.AtlasHelpers;
        const name = state.activeWorldData?.name || 'world';
        const ending = {canvas: 'canvas', graphml: 'graphml', svg: 'svg', gedcom: 'ged'}[format];
        const stem = format === 'gedcom' ? `${name} families` : `${name} relations`;
        Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(stem)}.${ending}`, {document: doc});
        say(target, t('Downloaded.'));
      } catch (error) { say(target, error.message); }
    }

    /* A GEDCOM file read, then its plan shown before anything is written. */
    async function readGedcom(target, input) {
      const file = input.files?.[0];
      input.value = '';
      const world = state.activeWorldId;
      if (!file || !world) return;
      const text = await file.text();
      const ask = async apply => {
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/family-tree/gedcom`, {
          method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text, apply})});
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(body.error || t('The GEDCOM file could not be read'));
        return body;
      };
      const host = target.querySelector('#relations-gedcom-plan');
      try {
        say(target, t('Reading the family file…'));
        const plan = await ask(false);
        const fills = plan.update.reduce((sum, row) => sum + Object.keys(row.fill).length, 0);
        host.innerHTML = `<p>${escapeHtml(t('{file}: {people} people in {families} families.', {file: file.name, people: plan.people, families: plan.families}))}
          ${escapeHtml(t('New character pages: {pages}. Empty fields filled on pages you have: {fills}. Nothing you have written is changed.', {pages: plan.create.length, fills}))}</p>
          ${plan.create.length ? `<p class="side-note">${escapeHtml(plan.create.slice(0, 30).map(row => row.name).join(', '))}${plan.create.length > 30 ? '…' : ''}</p>` : ''}
          ${plan.create.length || plan.update.length ? `<button type="button" class="btn btn-primary btn-sm" id="relations-gedcom-apply" data-i18n="Bring these families in">${escapeHtml(t('Bring these families in'))}</button>` : ''}`;
        say(target, plan.create.length || plan.update.length ? '' : t('Everyone in that file is already written here.'));
        host.querySelector('#relations-gedcom-apply')?.addEventListener('click', async event => {
          event.target.disabled = true;
          try {
            const done = await ask(true);
            host.innerHTML = '';
            say(target, t('Made {made} character pages and filled {filled}.', {made: done.made.length, filled: done.filled.length}));
            reset();
            render();
          } catch (error) { event.target.disabled = false; say(target, error.message); }
        });
      } catch (error) { host.innerHTML = ''; say(target, error.message); }
    }

    function reset() { data = null; loadedFor = null; }

    return Object.freeze({render, reset, changeTie, askForTie});
  }

  return {create, layout, labelSpots, visibleEdges, neighbourhood, zoomed};
}));
