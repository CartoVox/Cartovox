/* Dynasty & succession studio: pan/zoom SVG dynasty canvas, branch & reign
 * editor, succession calculator (the built-in laws plus one the author
 * writes), and SVG/PDF poster export.
 * Loaded with the world workspace (zero Library startup bytes).
 */
(function attachAtlasDynastyStudio(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDynastyStudio = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function dynastyStudioModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // The heir's reason is the server's Text: said in the reader's language.
  const say = (sidecar, english) => globalThis.AtlasInterfaceLanguage?.say?.(sidecar, english) ?? english;

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  function activeWorldId() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  function uid(prefix) {
    return `${prefix}_${Math.random().toString(36).slice(2, 8)}`;
  }

  function layoutTree(members) {
    const byId = new Map(members.map(m => [m.id, m]));
    const gen = new Map();
    function depth(id, seen) {
      if (gen.has(id)) return gen.get(id);
      const m = byId.get(id);
      if (!m || !(m.parents || []).length) { gen.set(id, 0); return 0; }
      const vals = [];
      for (const p of m.parents) {
        if (byId.has(p) && !seen.has(p)) vals.push(depth(p, new Set([...seen, p])) + 1);
      }
      const d = vals.length ? Math.max(...vals) : 0;
      gen.set(id, d);
      return d;
    }
    for (const m of members) depth(m.id, new Set([m.id]));
    for (const m of members) {
      for (const sp of m.spouses || []) {
        if (gen.has(sp) && !(byId.get(sp)?.parents || []).length && (m.parents || []).length) {
          gen.set(sp, gen.get(m.id));
        }
      }
    }
    const rows = new Map();
    for (const m of members) {
      const g = gen.get(m.id) || 0;
      if (!rows.has(g)) rows.set(g, []);
      rows.get(g).push(m);
    }
    const cardW = 196, cardH = 88, gapX = 32, gapY = 64, padX = 48, padY = 48;
    const maxCols = Math.max(1, ...[...rows.values()].map(r => r.length));
    const width = Math.max(680, padX * 2 + maxCols * cardW + Math.max(0, maxCols - 1) * gapX);
    const nodes = [];
    const pos = new Map();
    for (const level of [...rows.keys()].sort((a, b) => a - b)) {
      const row = rows.get(level);
      const rowW = row.length * cardW + Math.max(0, row.length - 1) * gapX;
      const startX = Math.round((width - rowW) / 2);
      const y = padY + level * (cardH + gapY);
      row.forEach((m, i) => {
        const x = startX + i * (cardW + gapX);
        pos.set(m.id, { x, y, w: cardW, h: cardH });
        nodes.push({ ...m, x, y, w: cardW, h: cardH });
      });
    }
    const edges = [];
    const seenSp = new Set();
    for (const m of members) {
      for (const p of m.parents || []) {
        if (pos.has(p)) edges.push({ from: p, to: m.id, kind: m.branch || 'main' });
      }
      for (const sp of m.spouses || []) {
        if (pos.has(sp)) {
          const key = [m.id, sp].sort().join('|');
          if (!seenSp.has(key)) { seenSp.add(key); edges.push({ from: m.id, to: sp, kind: 'marriage' }); }
        }
      }
    }
    const height = Math.max(360, padY * 2 + Math.max(1, rows.size) * (cardH + gapY));
    return { nodes, edges, width, height };
  }

  function init(doc) {
    if (!doc || doc.__atlasDynastyStudio) return;
    const trigger = doc.getElementById('btn-open-dynasty');
    const dialog = doc.getElementById('dynasty-dialog');
    if (!trigger || !dialog) return;
    doc.__atlasDynastyStudio = true;

    const closeBtn = doc.getElementById('dynasty-close');
    const canvasWrap = doc.getElementById('dynasty-canvas-wrap');
    const svgHost = doc.getElementById('dynasty-canvas');
    const statusEl = doc.getElementById('dynasty-status');
    const heirEl = doc.getElementById('dynasty-heir-result');
    const throneName = doc.getElementById('dynasty-throne-name');
    const throneLaw = doc.getElementById('dynasty-throne-law');
    const customLaw = doc.getElementById('dynasty-custom-law');
    const customName = doc.getElementById('dynasty-custom-name');
    const customSex = doc.getElementById('dynasty-custom-sex');
    const customOrder = doc.getElementById('dynasty-custom-order');
    const customKin = doc.getElementById('dynasty-custom-kin');
    const throneRuler = doc.getElementById('dynasty-throne-ruler');
    const throneElect = doc.getElementById('dynasty-throne-elective');
    const memberSelect = doc.getElementById('dynasty-member-select');
    const memberName = doc.getElementById('dynasty-member-name');
    const memberHouse = doc.getElementById('dynasty-member-house');
    const memberBranch = doc.getElementById('dynasty-member-branch');
    const memberCadet = doc.getElementById('dynasty-member-cadet');
    const memberParent = doc.getElementById('dynasty-member-parent');
    const memberSpouse = doc.getElementById('dynasty-member-spouse');
    const memberSex = doc.getElementById('dynasty-member-sex');
    const memberBorn = doc.getElementById('dynasty-member-born');
    const memberDied = doc.getElementById('dynasty-member-died');
    const memberRegnal = doc.getElementById('dynasty-member-regnal');
    const memberReignStart = doc.getElementById('dynasty-member-reign-start');
    const memberReignEnd = doc.getElementById('dynasty-member-reign-end');
    const addMemberBtn = doc.getElementById('dynasty-add-member');
    const applyMemberBtn = doc.getElementById('dynasty-apply-member');
    const removeMemberBtn = doc.getElementById('dynasty-remove-member');
    const saveBtn = doc.getElementById('dynasty-save');
    const exportSvgBtn = doc.getElementById('dynasty-export-svg');
    const exportPdfBtn = doc.getElementById('dynasty-export-pdf');
    const zoomInBtn = doc.getElementById('dynasty-zoom-in');
    const zoomOutBtn = doc.getElementById('dynasty-zoom-out');
    const zoomFitBtn = doc.getElementById('dynasty-zoom-fit');

    let data = { revision: '', members: [], thrones: [], houses: [], laws: [] };
    let selectedId = '';
    let panX = 0, panY = 0, zoom = 1;
    let drag = null;
    // A law or ruler change drops the heir the server last worked out.
    let heirStale = false;
    // Sketched members taken off the tree since the last save.
    let removed = new Set();
    // The member whose fields were typed in since the form was filled, and
    // whether anything at all waits for Save.
    let typed = false, unsaved = false;
    let loading = 0;

    function readCustomForm() {
      return {
        name: (customName?.value || '').trim(),
        sex: customSex?.value || 'any',
        order: customOrder?.value || 'eldest',
        kin: customKin?.value || 'children',
      };
    }

    function storedThrone(tr) {
      const row = {
        id: tr.id, name: tr.name, house: tr.house || '',
        law: tr.law || 'primogeniture', ruler_id: tr.ruler_id || '',
        elective_heir_id: tr.elective_heir_id || '',
      };
      // Only a law the author wrote carries parameters. Any other law is
      // stored as it was, so a save does not rewrite a realm's existing law.
      if (row.law === 'custom') {
        const spec = tr.custom || {};
        row.custom = {
          name: spec.name || '',
          sex: spec.sex || 'any',
          order: spec.order || 'eldest',
          kin: spec.kin || 'children',
        };
      }
      return row;
    }

    function activeThrone() {
      if (!data.thrones.length) {
        data.thrones.push({
          id: 'throne-1', name: t('The Crown'), house: '', law: 'primogeniture',
          ruler_id: data.members[0]?.id || '', elective_heir_id: '',
        });
      }
      return data.thrones[0];
    }

    function applyTransform() {
      const g = svgHost?.querySelector?.('#dynasty-viewport');
      if (g) g.setAttribute('transform', `translate(${panX},${panY}) scale(${zoom})`);
    }

    function renderCanvas() {
      if (!svgHost) return;
      const throne = activeThrone();
      const heirId = throne?.current_heir?.id || '';
      const rulerId = throne?.ruler_id || '';
      const { nodes, edges, width, height } = layoutTree(data.members);
      const byId = new Map(nodes.map(n => [n.id, n]));
      /* A small house is drawn at its own size in the middle of the board,
         not blown up to fill it: one member used to fill the whole canvas. */
      const boardW = Math.max(width, 720), boardH = Math.max(height, 400);
      svgHost.setAttribute('viewBox', `${-(boardW - width) / 2} ${-(boardH - height) / 2} ${boardW} ${boardH}`);

      const edgeMarkup = edges.map(edge => {
        const a = byId.get(edge.from), b = byId.get(edge.to);
        if (!a || !b) return '';
        if (edge.kind === 'marriage') {
          const x1 = a.x < b.x ? a.x + a.w : b.x + b.w;
          const x2 = a.x < b.x ? b.x : a.x;
          const y = a.y + a.h / 2;
          return `<line class="dynasty-edge is-marriage" x1="${x1}" y1="${y}" x2="${x2}" y2="${y}"/>`
            + `<text class="dynasty-marriage-mark" x="${(x1 + x2) / 2}" y="${y - 5}" text-anchor="middle">⚭</text>`;
        }
        const x1 = a.x + a.w / 2, y1 = a.y + a.h, x2 = b.x + b.w / 2, y2 = b.y, my = (y1 + y2) / 2;
        return `<path class="dynasty-edge is-${esc(edge.kind)}" d="M${x1},${y1} V${my} H${x2} V${y2}"/>`;
      }).join('');

      const nodeMarkup = nodes.map(n => {
        const isRuler = n.id === rulerId;
        const isHeir = n.id === heirId;
        const isSel = n.id === selectedId;
        const cls = ['dynasty-node', `is-${n.branch || 'main'}`, isRuler ? 'is-ruler' : '', isHeir ? 'is-heir' : '', isSel ? 'is-selected' : '']
          .filter(Boolean).join(' ');
        const display = `${n.name}${n.regnal_number ? ` ${n.regnal_number}` : ''}`;
        const houseLine = [n.cadet_house || n.house, n.branch === 'cadet' ? `(${t('Cadet branch')})` : n.branch === 'illegitimate' ? `(${t('Illegitimate')})` : ''].filter(Boolean).join(' ');
        const reign = (n.reign_start || n.reign_end)
          ? t('r. {start}–{end}', { start: n.reign_start || '?', end: n.reign_end || n.died || t('present') }) : '';
        const life = [n.born, n.died].filter(Boolean).join('–');
        const meta = [reign, life].filter(Boolean).join(' · ');
        const badge = isRuler ? t('Ruler') : isHeir ? t('Current heir') : '';
        return `<g class="${cls}" data-dynasty-node="${esc(n.id)}" tabindex="0">`
          + `<rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="6"/>`
          + `<text class="dynasty-node-name" x="${n.x + 10}" y="${n.y + 22}">${esc(display.slice(0, 24))}</text>`
          + (houseLine ? `<text class="dynasty-node-sub" x="${n.x + 10}" y="${n.y + 40}">${esc(houseLine.slice(0, 26))}</text>` : '')
          + (meta ? `<text class="dynasty-node-sub" x="${n.x + 10}" y="${n.y + 56}">${esc(meta.slice(0, 28))}</text>` : '')
          + (badge ? `<text class="dynasty-node-badge" x="${n.x + 10}" y="${n.y + 74}">${esc(badge)}</text>` : '')
          + '</g>';
      }).join('');

      // An empty house says how to begin, instead of a blank board.
      if (!nodes.length) {
        svgHost.setAttribute('viewBox', '0 0 640 240');
        svgHost.innerHTML = `<text class="dynasty-empty" x="320" y="112" text-anchor="middle">${esc(t('No one in this family yet.'))}</text>`
          + `<text class="dynasty-empty-hint" x="320" y="140" text-anchor="middle">${esc(t('Add member to begin the tree, then choose a succession law.'))}</text>`;
        return;
      }
      svgHost.innerHTML = `<g id="dynasty-viewport" transform="translate(${panX},${panY}) scale(${zoom})">${edgeMarkup}${nodeMarkup}</g>`;
      svgHost.querySelectorAll('[data-dynasty-node]').forEach(el => {
        el.addEventListener('click', () => {
          keepTyped();
          selectedId = el.getAttribute('data-dynasty-node') || '';
          syncMemberForm();
          renderCanvas();
        });
      });
    }

    function fillSelect(sel, emptyLabel, excludeId = '') {
      if (!sel) return;
      const prev = sel.value;
      sel.replaceChildren();
      const none = doc.createElement('option');
      none.value = '';
      none.textContent = emptyLabel;
      sel.append(none);
      for (const m of data.members) {
        if (m.id === excludeId) continue;
        const opt = doc.createElement('option');
        opt.value = m.id;
        opt.textContent = m.regnal_number ? `${m.name} ${m.regnal_number}` : m.name;
        sel.append(opt);
      }
      if ([...sel.options].some(o => o.value === prev)) sel.value = prev;
    }

    function syncMemberForm() {
      typed = false;
      fillSelect(memberSelect, t('Select member'));
      if (selectedId && [...(memberSelect?.options || [])].some(o => o.value === selectedId)) {
        memberSelect.value = selectedId;
      } else {
        selectedId = data.members[0]?.id || '';
        if (memberSelect) memberSelect.value = selectedId;
      }
      const m = data.members.find(row => row.id === selectedId) || null;
      fillSelect(memberParent, t('No parent'), m?.id || '');
      fillSelect(memberSpouse, t('No spouse'), m?.id || '');
      if (memberName) memberName.value = m?.name || '';
      if (memberHouse) memberHouse.value = m?.house || '';
      if (memberBranch) memberBranch.value = m?.branch || 'main';
      if (memberCadet) memberCadet.value = m?.cadet_house || '';
      if (memberParent) memberParent.value = (m?.parents || [])[0] || '';
      if (memberSpouse) memberSpouse.value = (m?.spouses || [])[0] || '';
      if (memberSex) memberSex.value = m?.sex || 'U';
      if (memberBorn) memberBorn.value = m?.born || '';
      if (memberDied) memberDied.value = m?.died || '';
      if (memberRegnal) memberRegnal.value = m?.regnal_number || '';
      if (memberReignStart) memberReignStart.value = m?.reign_start || '';
      if (memberReignEnd) memberReignEnd.value = m?.reign_end || '';
      // A person with a page of their own is removed there, not here.
      if (removeMemberBtn) {
        removeMemberBtn.disabled = !m || Boolean(m.from_character);
        removeMemberBtn.title = m?.from_character
          ? t('{name} has a character page. Remove the page in the Manuscript.', { name: m.name }) : '';
      }
    }

    function syncThroneForm() {
      const throne = activeThrone();
      fillSelect(throneRuler, t('No current ruler'));
      fillSelect(throneElect, t('Automatic (law default)'));
      if (throneName) throneName.value = throne.name || '';
      if (throneLaw) throneLaw.value = throne.law || 'primogeniture';
      const spec = throne.custom || {};
      if (customName) customName.value = spec.name || '';
      if (customSex) customSex.value = spec.sex || 'any';
      if (customOrder) customOrder.value = spec.order || 'eldest';
      if (customKin) customKin.value = spec.kin || 'children';
      if (customLaw) customLaw.hidden = (throne.law || 'primogeniture') !== 'custom';
      if (throneRuler) throneRuler.value = throne.ruler_id || '';
      if (throneElect) throneElect.value = throne.elective_heir_id || '';
      if (heirEl) {
        const heir = !heirStale && throne.current_heir;
        const line = (throne.line_of_succession || []).slice(0, 5).map((r, i) => `${i + 1}. ${r.name}`).join(' → ');
        heirEl.textContent = heir
          ? t('Current heir: {name} ({reason}). Line: {line}', { name: heir.name, reason: say(heir.i18n?.reason, heir.reason), line })
          : heirStale && data.members.length ? t('Save the dynasty to work out the heir under this law.')
            : t('No eligible living heir calculated yet.');
      }
    }

    function syncAll() {
      syncMemberForm();
      syncThroneForm();
      renderCanvas();
    }

    async function load() {
      const worldId = activeWorldId();
      if (!worldId) return;
      const ask = ++loading;
      // Until this world's family is read there is none to show or to save.
      data = { revision: '', members: [], thrones: [], houses: [], laws: [] };
      selectedId = '';
      unsaved = false;
      removed = new Set();
      syncAll();
      svgHost?.replaceChildren?.();
      if (saveBtn) saveBtn.disabled = true;
      if (statusEl) statusEl.textContent = t('Loading dynasty…');
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/dynasty`);
        const body = await res.json();
        if (ask !== loading) return;
        if (!res.ok) throw new Error(body.error || t('Could not load dynasty.'));
        data = body;
        if (saveBtn) saveBtn.disabled = false;
        panX = 0; panY = 0; zoom = 1;
        heirStale = false;
        removed = new Set();
        syncAll();
        if (statusEl) statusEl.textContent = '';
      } catch (err) {
        if (ask === loading && statusEl) statusEl.textContent = err.message || t('Could not load dynasty.');
      }
    }

    /* The form shows a member's first parent and first spouse; the others a
       character page or an earlier marriage gave are kept beside them. */
    function withFirst(kin, first) {
      return [...new Set([first, ...(kin || []).slice(1)].filter(Boolean))];
    }

    /* What was typed about a member stays with them when another is chosen,
       added or removed; Save writes it. */
    function keepTyped() {
      if (typed) applyCurrentMemberEdits();
      typed = false;
    }

    function applyCurrentMemberEdits() {
      const m = data.members.find(row => row.id === selectedId);
      if (!m) return;
      m.name = (memberName?.value || '').trim() || m.name;
      m.house = (memberHouse?.value || '').trim();
      m.branch = memberBranch?.value || 'main';
      m.cadet_house = (memberCadet?.value || '').trim();
      m.parents = withFirst(m.parents, memberParent?.value);
      const before = m.spouses || [];
      m.spouses = withFirst(before, memberSpouse?.value);
      // A marriage is written on both sides: one taken off comes off both.
      for (const row of data.members) {
        if (before.includes(row.id) && !m.spouses.includes(row.id)) row.spouses = (row.spouses || []).filter(id => id !== m.id);
      }
      m.sex = memberSex?.value || 'U';
      m.born = (memberBorn?.value || '').trim();
      m.died = (memberDied?.value || '').trim();
      m.regnal_number = (memberRegnal?.value || '').trim();
      m.reign_start = (memberReignStart?.value || '').trim();
      m.reign_end = (memberReignEnd?.value || '').trim();
    }

    async function save() {
      const worldId = activeWorldId();
      if (!worldId) return;
      applyCurrentMemberEdits();
      const throne = activeThrone();
      throne.name = (throneName?.value || '').trim() || t('The Crown');
      throne.law = throneLaw?.value || 'primogeniture';
      throne.ruler_id = throneRuler?.value || '';
      throne.elective_heir_id = throneElect?.value || '';
      if (throne.law === 'custom') throne.custom = readCustomForm();
      const membersMap = Object.fromEntries([...removed].map(id => [id, null]));
      for (const m of data.members) {
        membersMap[m.id] = {
          name: m.name, house: m.house, cadet_house: m.cadet_house, branch: m.branch,
          parents: m.parents || [], spouses: m.spouses || [], sex: m.sex || 'U',
          born: m.born || '', died: m.died || '', regnal_number: m.regnal_number || '',
          reign_start: m.reign_start || '', reign_end: m.reign_end || '',
        };
      }
      if (statusEl) statusEl.textContent = t('Saving dynasty…');
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/dynasty`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            revision: data.revision,
            members: membersMap,
            thrones: data.thrones.map(storedThrone),
          }),
        });
        const body = await res.json();
        if (!res.ok) throw new Error(body.error || t('Could not save dynasty.'));
        data = body;
        heirStale = false;
        removed = new Set();
        unsaved = false;
        syncAll();
        globalThis.CartovoxRecords?.kept(dialog, worldId);
        if (statusEl) statusEl.textContent = t('Dynasty and succession saved. Manuscript continuity checks now read this heir.');
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not save dynasty.');
      }
    }

    async function exportPoster(format) {
      const worldId = activeWorldId();
      if (!worldId) return;
      await globalThis.AtlasHelpers?.warnUndrawableScripts?.(worldId);
      const throne = activeThrone();
      const q = new URLSearchParams({ format, throne: throne?.id || '' });
      if (statusEl) statusEl.textContent = t('Preparing dynasty poster…');
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/dynasty-poster?${q}`);
        if (!res.ok) throw new Error(t('Could not export dynasty poster.'));
        const blob = await res.blob();
        const url = globalThis.URL.createObjectURL(blob);
        try {
          const a = doc.createElement('a');
          a.href = url;
          a.download = `dynasty-poster.${format}`;
          a.click();
        } finally {
          globalThis.URL.revokeObjectURL?.(url);
        }
        if (statusEl) statusEl.textContent = t('Dynasty poster exported.');
      } catch (err) {
        if (statusEl) statusEl.textContent = err.message || t('Could not export dynasty poster.');
      }
    }

    trigger.addEventListener('click', () => {
      if (!activeWorldId()) return;
      if (!dialog.open) dialog.showModal();
      load();
    });
    /* Unsaved work on the tree is asked about, never dropped by a close. */
    let asking = false;
    async function leave() {
      const ask = globalThis.requestConfirmation;
      if (asking) return;
      if (unsaved) keepTyped();
      asking = true;
      const stay = unsaved && ask && !await ask({
        title: t('Discard your changes to “{title}”?', { title: activeThrone().name || t('The Crown') }),
        description: t('They have not been saved.'), confirmLabel: t('Discard changes'),
      });
      asking = false;
      if (stay) return;
      unsaved = false;
      dialog.close();
    }
    closeBtn?.addEventListener('click', leave);
    dialog.addEventListener('cancel', event => { event.preventDefault(); leave(); });
    for (const kind of ['input', 'change']) dialog.addEventListener(kind, event => {
      if (event.target === memberSelect) return;
      unsaved = true;
      if (event.target.id?.startsWith('dynasty-member-')) typed = true;
    });
    memberSelect?.addEventListener('change', () => { keepTyped(); selectedId = memberSelect.value; syncMemberForm(); renderCanvas(); });
    addMemberBtn?.addEventListener('click', () => {
      keepTyped();
      unsaved = true;
      const id = uid('dyn');
      const created = {
        id, name: t('New member'), house: activeThrone().house || '', cadet_house: '',
        branch: 'main', parents: selectedId ? [selectedId] : [], spouses: [],
        sex: 'U', born: '', died: '', regnal_number: '', reign_start: '', reign_end: '',
      };
      data.members.push(created);
      selectedId = id;
      syncAll();
      memberName?.focus?.();
    });
    removeMemberBtn?.addEventListener('click', () => {
      const gone = data.members.find(row => row.id === selectedId);
      if (!gone || gone.from_character) return;
      unsaved = true;
      removed.add(gone.id);
      data.members = data.members.filter(row => row.id !== gone.id);
      for (const row of data.members) {
        row.parents = (row.parents || []).filter(id => id !== gone.id);
        row.spouses = (row.spouses || []).filter(id => id !== gone.id);
      }
      for (const throne of data.thrones) {
        if (throne.ruler_id === gone.id) throne.ruler_id = '';
        if (throne.elective_heir_id === gone.id) throne.elective_heir_id = '';
        delete throne.current_heir;
        throne.line_of_succession = [];
      }
      heirStale = true;
      selectedId = '';
      syncAll();
      if (statusEl) statusEl.textContent = t('{name} is off the tree. Save the dynasty to keep the change.', { name: gone.name });
    });
    applyMemberBtn?.addEventListener('click', () => { applyCurrentMemberEdits(); syncAll(); });
    /* The board shows a change of ruler or law as it is made; the heir the
       server worked out under the old choice no longer stands until Save. */
    function noteThroneEdit() {
      const throne = activeThrone();
      throne.name = (throneName?.value || '').trim() || throne.name;
      const law = throneLaw?.value || 'primogeniture';
      // Keep the written parameters when the author steps away and back,
      // but only a chosen "your own law" is what gets saved.
      if (law === 'custom' || throne.law === 'custom') throne.custom = readCustomForm();
      throne.law = law;
      throne.ruler_id = throneRuler?.value || '';
      throne.elective_heir_id = throneElect?.value || '';
      delete throne.current_heir;
      throne.line_of_succession = [];
      heirStale = true;
      syncThroneForm();
      renderCanvas();
    }
    for (const control of [throneLaw, throneRuler, throneElect, customSex, customOrder, customKin]) {
      control?.addEventListener('change', noteThroneEdit);
    }
    customName?.addEventListener('input', () => {
      const throne = activeThrone();
      if ((throne.law || throneLaw?.value) === 'custom') throne.custom = readCustomForm();
    });
    saveBtn?.addEventListener('click', save);
    exportSvgBtn?.addEventListener('click', () => exportPoster('svg'));
    exportPdfBtn?.addEventListener('click', () => exportPoster('pdf'));
    zoomInBtn?.addEventListener('click', () => { zoom = Math.min(3, zoom * 1.25); applyTransform(); });
    zoomOutBtn?.addEventListener('click', () => { zoom = Math.max(0.35, zoom / 1.25); applyTransform(); });
    zoomFitBtn?.addEventListener('click', () => { panX = 0; panY = 0; zoom = 1; applyTransform(); });

    canvasWrap?.addEventListener('wheel', e => {
      e.preventDefault();
      zoom = Math.max(0.35, Math.min(3, zoom * (e.deltaY < 0 ? 1.12 : 0.89)));
      applyTransform();
    }, { passive: false });
    canvasWrap?.addEventListener('pointerdown', e => {
      if (e.target.closest?.('[data-dynasty-node]') || e.button !== 0) return;
      drag = { x: e.clientX - panX, y: e.clientY - panY };
    });
    canvasWrap?.addEventListener('pointermove', e => {
      if (!drag) return;
      panX = e.clientX - drag.x;
      panY = e.clientY - drag.y;
      applyTransform();
    });
    canvasWrap?.addEventListener('pointerup', () => { drag = null; });
    canvasWrap?.addEventListener('pointercancel', () => { drag = null; });
  }

  return { init, layoutTree };
}));
