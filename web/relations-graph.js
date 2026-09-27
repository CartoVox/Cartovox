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

  const GROUP_COLOURS = {realm: '#e4b85f', culture: '#77caba', character: '#c678d8', imported: '#e57b6f'};
  const EDGE_COLOURS = {people: '#77caba', family: '#c678d8', vassal: '#f0b35a', imported: '#e57b6f'};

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
        const pull = (d - ideal) / d * 0.08;
        move.get(edge.from).x += dx * pull; move.get(edge.from).y += dy * pull;
        move.get(edge.to).x -= dx * pull; move.get(edge.to).y -= dy * pull;
      }
      for (const node of nodes) {
        const p = at.get(node.id), m = move.get(node.id);
        const step = Math.hypot(m.x, m.y), cap = 30 * heat + 1;
        const k = step > cap ? cap / step : 1;
        p.x = Math.max(30, Math.min(width - 30, p.x + m.x * k + (width / 2 - p.x) * 0.002));
        p.y = Math.max(20, Math.min(height - 20, p.y + m.y * k + (height / 2 - p.y) * 0.002));
      }
    }
    return at;
  }

  /* The edges shown: by kind, and friendly ties only when asked (between
     realms of one people they are everywhere). */
  function visibleEdges(edges, shown, friendly) {
    return edges.filter(edge => shown.has(edge.kind) && (friendly || edge.label !== 'Friendly'));
  }

  function create(context) {
    const {document: doc, state, escapeHtml, host, openEntry} = context;
    const request = context.fetch;
    let data = null, loadedFor = null, shown = new Set(['stance', 'vassal', 'people', 'family', 'imported']);
    let friendly = false, loading = false;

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

    function render() {
      const target = host();
      if (!target) return;
      if (!state.activeWorldId) { target.innerHTML = '<p class="side-note">Open a world to see its web of relations.</p>'; return; }
      if (loadedFor !== stamp()) {
        target.innerHTML = '<p class="side-note" id="relations-graph-status">Reading the web of relations…</p>';
        load();
        return;
      }
      const edges = visibleEdges(data.edges || [], shown, friendly);
      const tied = new Set(edges.flatMap(edge => [edge.from, edge.to]));
      const nodes = (data.nodes || []).filter(node => tied.has(node.id));
      const width = 900, height = Math.max(420, Math.min(900, 260 + nodes.length * 6));
      const at = layout(nodes, edges, {width, height});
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
        return `<g class="relations-node${node.entry ? ' is-entry' : ''}" transform="translate(${p.x.toFixed(1)} ${p.y.toFixed(1)})"${open}
                   aria-label="${escapeHtml(node.name)}, ${escapeHtml(node.kind_label)}" style="--node:${colour}">
                  <circle r="${node.group === 'realm' ? 7 : 5.5}"></circle><text dy="-10" text-anchor="middle">${escapeHtml(node.name)}</text>
                  <title>${escapeHtml(node.name)} · ${escapeHtml(node.kind_label)}</title></g>`;
      }).join('');
      const kinds = (data.kinds || []).map(kind =>
        `<label><input type="checkbox" data-relations-kind="${escapeHtml(kind.id)}"${shown.has(kind.id) ? ' checked' : ''}> ${escapeHtml(kind.label)}</label>`).join('');
      target.innerHTML = `
        <section class="relations-view" aria-label="Web of relations">
          <h2>Web of relations</h2>
          <p class="side-note">Every relation this world records: realms' stances and vassals, their peoples, the families written on character pages, and the relationships drawn between imported notes. Click a name to open its dossier.</p>
          <div class="relations-filters">${kinds}
            <label><input type="checkbox" id="relations-friendly"${friendly ? ' checked' : ''}> Friendly ties</label></div>
          ${nodes.length ? `<svg id="relations-graph" class="relations-graph" viewBox="0 0 ${width} ${height}" role="img" aria-label="Web of relations: ${nodes.length} names, ${edges.length} ties">
            <defs><marker id="relations-arrow" viewBox="0 0 10 10" refX="16" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 Z" fill="#b8b2a2"/></marker></defs>${lines}${dots}</svg>`
            : `<p class="side-note" id="relations-graph-status">${escapeHtml(data.error || 'Nothing is tied to anything yet: set relations between realms, name a character\'s family, or relate imported notes.')}</p>`}
          <p class="side-note">${nodes.length} names · ${edges.length} ties</p>
        </section>`;
      target.querySelectorAll('[data-relations-kind]').forEach(box => box.addEventListener('change', () => {
        if (box.checked) shown.add(box.dataset.relationsKind); else shown.delete(box.dataset.relationsKind);
        render();
      }));
      target.querySelector('#relations-friendly')?.addEventListener('change', event => { friendly = event.target.checked; render(); });
      target.querySelectorAll('.relations-node[data-gazetteer-id]').forEach(item => {
        const open = () => openEntry?.(item.dataset.gazetteerId);
        item.addEventListener('click', open);
        item.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); open(); } });
      });
    }

    function reset() { data = null; loadedFor = null; }

    return Object.freeze({render, reset});
  }

  return {create, layout, visibleEdges};
}));
