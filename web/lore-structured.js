/* Structured worldbuilding editors (Magic system, Pantheon tree, Faction org chart).
 *
 * Each editor writes an ordinary entry into lore_overrides.json (Markdown in
 * `notes[slug]` with [[ ]] wiki links, plus validated structured fields in
 * `note_meta[slug].structured`), so Gazetteer search, Library search, World
 * Bible export and [[ ]] links all read it with no separate storage system.
 */
(function attachAtlasLoreStructured(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLoreStructured = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function loreStructuredModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const KINDS = Object.freeze(['magic_system', 'pantheon', 'faction_chart']);
  const KIND_CATEGORY = Object.freeze({
    magic_system: 'magic',
    pantheon: 'faith',
    faction_chart: 'faction',
  });
  const KIND_LABELS = Object.freeze({
    magic_system: 'Magic system',
    pantheon: 'Pantheon',
    faction_chart: 'Faction org chart',
  });
  const PANTHEON_RELATIONS = Object.freeze([
    'sibling of',
    'consort of',
    'rival of',
    'allied with',
    'created',
    'bound by',
    'mentor of',
  ]);

  function escDefault(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  function inlineLinksDefault(text, esc = escDefault) {
    const raw = String(text ?? '');
    let out = '';
    let last = 0;
    const re = /\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g;
    let match;
    while ((match = re.exec(raw)) !== null) {
      out += esc(raw.slice(last, match.index));
      const target = match[1].trim();
      const label = (match[2] || target).trim();
      out += `<button type="button" class="wikilink ms-wikilink" data-wikilink="${esc(target)}">${esc(label)}</button>`;
      last = match.index + match[0].length;
    }
    out += esc(raw.slice(last));
    return out;
  }

  function uid(prefix) {
    return `${prefix}_${Math.random().toString(36).slice(2, 8)}`;
  }

  function defaultData(kind) {
    if (kind === 'magic_system') {
      return {
        kind: 'magic_system',
        summary: '',
        sources: [{ name: '', detail: '' }],
        rules: [''],
        costs: [''],
        practitioners: [{ name: '', role: '' }],
        links: [],
      };
    }
    if (kind === 'pantheon') {
      return {
        kind: 'pantheon',
        summary: '',
        deities: [
          { id: 'd1', name: '', domains: [], epithet: '', parent: '' },
          { id: 'd2', name: '', domains: [], epithet: '', parent: 'd1' },
        ],
        relationships: [],
      };
    }
    return {
      kind: 'faction_chart',
      summary: '',
      offices: [
        { id: 'o1', rank: '', office: '', holder: '', reports_to: '', note: '' },
        { id: 'o2', rank: '', office: '', holder: '', reports_to: 'o1', note: '' },
      ],
    };
  }

  function cleanText(value, limit = 400) {
    return String(value ?? '').replace(/\r/g, ' ').replace(/\s+/g, ' ').trim().slice(0, limit);
  }

  function cleanDomains(value) {
    const parts = Array.isArray(value) ? value : String(value ?? '').split(/[,;]+/);
    const out = [];
    const seen = new Set();
    for (const part of parts) {
      const text = cleanText(part, 80);
      if (!text || seen.has(text.toLowerCase())) continue;
      seen.add(text.toLowerCase());
      out.push(text);
      if (out.length >= 12) break;
    }
    return out;
  }

  function breakCycles(rows, parentKey) {
    const byId = new Map(rows.map(row => [row.id, row]));
    for (const row of rows) {
      const parent = String(row[parentKey] || '').trim();
      if (!parent || parent === row.id || !byId.has(parent)) {
        row[parentKey] = '';
        continue;
      }
      const seen = new Set([row.id]);
      let cursor = parent;
      let loop = false;
      while (cursor) {
        if (seen.has(cursor)) { loop = true; break; }
        seen.add(cursor);
        cursor = byId.get(cursor)?.[parentKey] || '';
      }
      if (loop) row[parentKey] = '';
    }
    return rows;
  }

  function normalize(kind, data = {}, scope = null) {
    const summary = cleanText(data.summary, 2000);
    if (kind === 'magic_system') {
      const sources = (data.sources || []).map(item => ({
        name: cleanText(item?.name, 140),
        detail: cleanText(item?.detail, 400),
      })).filter(row => row.name || row.detail).map(row => ({
        name: row.name || row.detail.slice(0, 60), detail: row.detail,
      }));
      const rules = (data.rules || []).map(item => cleanText(item, 400)).filter(Boolean);
      const costs = (data.costs || []).map(item => cleanText(item, 400)).filter(Boolean);
      const practitioners = (data.practitioners || []).map(item => ({
        name: cleanText(item?.name, 140),
        role: cleanText(item?.role, 400),
      })).filter(row => row.name || row.role).map(row => ({
        name: row.name || row.role.slice(0, 60), role: row.role,
      }));
      const links = [];
      const seen = new Set();
      const rawLinks = [...(data.links || []), ...((scope && Array.isArray(scope.entries)) ? scope.entries : [])];
      for (const item of rawLinks) {
        const name = cleanText(typeof item === 'string' ? item : item?.name, 120);
        const id = cleanText(typeof item === 'string' ? '' : item?.id, 100);
        const kind_label = cleanText(typeof item === 'string' ? '' : item?.kind_label, 60);
        const key = (id || name).toLowerCase();
        if (!name || seen.has(key)) continue;
        seen.add(key);
        links.push({ id, name, kind_label });
      }
      return { kind: 'magic_system', summary, sources, rules, costs, practitioners, links };
    }
    if (kind === 'pantheon') {
      const deities = [];
      const seenIds = new Set();
      (data.deities || []).forEach((item, idx) => {
        const name = cleanText(item?.name, 140);
        if (!name) return;
        let id = cleanText(item?.id, 64).replace(/[^A-Za-z0-9_.-]/g, '') || `d${idx + 1}`;
        while (seenIds.has(id)) id = `${id}_${idx + 1}`;
        seenIds.add(id);
        deities.push({
          id,
          name,
          domains: cleanDomains(item?.domains),
          epithet: cleanText(item?.epithet, 160),
          parent: String(item?.parent || '').trim(),
        });
      });
      breakCycles(deities, 'parent');
      const valid = new Set(deities.map(row => row.id));
      const relationships = [];
      const seenRel = new Set();
      for (const item of data.relationships || []) {
        const source = String(item?.source || '').trim();
        const target = String(item?.target || '').trim();
        const relation = cleanText(item?.relation, 60) || 'allied with';
        const note = cleanText(item?.note, 200);
        if (!valid.has(source) || !valid.has(target) || source === target) continue;
        const key = `${source}|${target}|${relation.toLowerCase()}`;
        if (seenRel.has(key)) continue;
        seenRel.add(key);
        relationships.push({ source, target, relation, note });
      }
      return { kind: 'pantheon', summary, deities, relationships };
    }
    const offices = [];
    const seenIds = new Set();
    (data.offices || []).forEach((item, idx) => {
      const rank = cleanText(item?.rank, 100);
      const office = cleanText(item?.office, 140);
      const holder = cleanText(item?.holder, 140);
      if (!rank && !office && !holder) return;
      let id = cleanText(item?.id, 64).replace(/[^A-Za-z0-9_.-]/g, '') || `o${idx + 1}`;
      while (seenIds.has(id)) id = `${id}_${idx + 1}`;
      seenIds.add(id);
      offices.push({
        id,
        rank,
        office: office || rank || holder,
        holder,
        reports_to: String(item?.reports_to || '').trim(),
        note: cleanText(item?.note, 240),
      });
    });
    breakCycles(offices, 'reports_to');
    return { kind: 'faction_chart', summary, offices };
  }

  function wikiRef(name) {
    const text = String(name || '').trim();
    if (!text) return '';
    return text.includes('[[') && text.includes(']]') ? text : `[[${text}]]`;
  }

  function renderMarkdown(title, structured, scope = null) {
    const clean = normalize(structured.kind, structured, scope);
    const lines = [`# ${cleanText(title, 120) || 'Untitled'}`];
    if (clean.summary) lines.push('', clean.summary);
    if (clean.kind === 'magic_system') {
      if (clean.sources.length) {
        lines.push('', '## Sources', '');
        for (const row of clean.sources) {
          lines.push(row.detail ? `- **${row.name}**: ${row.detail}` : `- **${row.name}**`);
        }
      }
      if (clean.rules.length) {
        lines.push('', '## Rules', '');
        for (const rule of clean.rules) lines.push(`- ${rule}`);
      }
      if (clean.costs.length) {
        lines.push('', '## Costs and limits', '');
        for (const cost of clean.costs) lines.push(`- ${cost}`);
      }
      if (clean.practitioners.length) {
        lines.push('', '## Practitioners', '');
        for (const row of clean.practitioners) {
          lines.push(row.role ? `- **${row.name}** — ${row.role}` : `- **${row.name}**`);
        }
      }
      if (clean.links.length) {
        lines.push('', '## Places and peoples', '');
        for (const item of clean.links) {
          const suffix = item.kind_label ? ` (${item.kind_label})` : '';
          lines.push(`- ${wikiRef(item.name)}${suffix}`);
        }
      }
    } else if (clean.kind === 'pantheon') {
      const byId = new Map(clean.deities.map(row => [row.id, row]));
      if (clean.deities.length) {
        lines.push('', '## Deities', '');
        for (const row of clean.deities) {
          const bits = [`**${row.name}**`];
          if (row.epithet) bits.push(`(${row.epithet})`);
          if (row.domains.length) bits.push(`— ${row.domains.join(', ')}`);
          if (row.parent && byId.has(row.parent)) bits.push(`[under ${byId.get(row.parent).name}]`);
          lines.push(`- ${bits.join(' ')}`);
        }
      }
      if (clean.relationships.length) {
        lines.push('', '## Relationships', '');
        for (const rel of clean.relationships) {
          const src = byId.get(rel.source)?.name || rel.source;
          const dst = byId.get(rel.target)?.name || rel.target;
          lines.push(`- ${src} — ${rel.relation} — ${dst}${rel.note ? `: ${rel.note}` : ''}`);
        }
      }
    } else if (clean.kind === 'faction_chart') {
      const byId = new Map(clean.offices.map(row => [row.id, row]));
      if (clean.offices.length) {
        lines.push('', '## Ranks and offices', '');
        for (const row of clean.offices) {
          const bits = [];
          if (row.rank) bits.push(`[${row.rank}]`);
          bits.push(`**${row.office}**`);
          if (row.holder) bits.push(`— ${row.holder}`);
          if (row.reports_to && byId.has(row.reports_to)) bits.push(`(reports to ${byId.get(row.reports_to).office})`);
          if (row.note) bits.push(`· ${row.note}`);
          lines.push(`- ${bits.join(' ')}`);
        }
      }
    }
    return `${lines.join('\n')}\n`;
  }

  function infoboxFields(structured) {
    const clean = normalize(structured.kind, structured);
    const fields = {};
    if (clean.kind === 'magic_system') {
      if (clean.sources.length) fields.Source = clean.sources.slice(0, 5).map(r => r.name).join(', ');
      if (clean.costs.length) fields.Cost = clean.costs.slice(0, 3).join('; ');
      if (clean.practitioners.length) fields['Who uses it'] = clean.practitioners.slice(0, 5).map(r => r.name).join(', ');
      if (clean.rules.length) fields.Limits = clean.rules.slice(0, 3).join('; ');
    } else if (clean.kind === 'pantheon') {
      if (clean.deities.length) {
        const names = clean.deities.map(r => r.name);
        fields.Worshipped = names.slice(0, 6).join(', ') + (names.length > 6 ? ` (+${names.length - 6})` : '');
      }
    } else if (clean.kind === 'faction_chart') {
      const roots = clean.offices.filter(r => !r.reports_to);
      const leaders = (roots.length ? roots : clean.offices).slice(0, 3).map(r => r.holder || r.office).filter(Boolean);
      if (leaders.length) fields.Leader = leaders.join(', ');
      if (clean.offices.length) fields.Members = `${clean.offices.length} office${clean.offices.length === 1 ? '' : 's'}`;
    }
    return fields;
  }

  function buildTree(rows, parentKey) {
    const byId = new Map(rows.map(row => [row.id, { ...row, children: [] }]));
    const roots = [];
    for (const row of rows) {
      const node = byId.get(row.id);
      const parent = row[parentKey];
      if (parent && parent !== row.id && byId.has(parent)) {
        byId.get(parent).children.push(node);
      } else {
        roots.push(node);
      }
    }
    return roots;
  }

  function treeHtml(structured, { escapeHtml = escDefault, inlineLinksHtml = null } = {}) {
    if (!structured || !KINDS.includes(structured.kind)) return '';
    const esc = escapeHtml;
    const inline = inlineLinksHtml || (text => inlineLinksDefault(text, esc));

    if (structured.kind === 'magic_system') {
      const parts = [];
      if ((structured.sources || []).length) {
        parts.push(`<div class="lore-magic-block"><h4>${esc(t('Sources'))}</h4><ul>${structured.sources.map(row =>
          `<li><strong>${inline(row.name)}</strong>${row.detail ? `<span> — ${inline(row.detail)}</span>` : ''}</li>`).join('')}</ul></div>`);
      }
      if ((structured.rules || []).length) {
        parts.push(`<div class="lore-magic-block"><h4>${esc(t('Rules'))}</h4><ul>${structured.rules.map(rule =>
          `<li>${inline(rule)}</li>`).join('')}</ul></div>`);
      }
      if ((structured.costs || []).length) {
        parts.push(`<div class="lore-magic-block"><h4>${esc(t('Costs and limits'))}</h4><ul>${structured.costs.map(cost =>
          `<li>${inline(cost)}</li>`).join('')}</ul></div>`);
      }
      if ((structured.practitioners || []).length) {
        parts.push(`<div class="lore-magic-block"><h4>${esc(t('Practitioners'))}</h4><ul>${structured.practitioners.map(row =>
          `<li><strong>${inline(row.name)}</strong>${row.role ? `<span> — ${inline(row.role)}</span>` : ''}</li>`).join('')}</ul></div>`);
      }
      if ((structured.links || []).length) {
        parts.push(`<div class="lore-magic-block"><h4>${esc(t('Places and peoples'))}</h4><div class="ms-chips">${structured.links.map(item =>
          item.id
            ? `<button type="button" class="ms-chip" data-gazetteer-id="${esc(item.id)}">${esc(item.name)}${item.kind_label ? `<small>${esc(item.kind_label)}</small>` : ''}</button>`
            : `<button type="button" class="ms-chip" data-wikilink="${esc(item.name)}">${esc(item.name)}${item.kind_label ? `<small>${esc(item.kind_label)}</small>` : ''}</button>`
        ).join('')}</div></div>`);
      }
      if (!parts.length) return `<p class="side-note" data-keep-note>${esc(t('Add sources, rules, costs or practitioners to build this magic system.'))}</p>`;
      return `<div class="lore-magic-grid" data-structured-view="magic_system">${parts.join('')}</div>`;
    }

    if (structured.kind === 'pantheon') {
      const deities = structured.deities || [];
      const roots = structured.tree || buildTree(deities, 'parent');
      if (!roots.length) {
        return `<p class="side-note" data-keep-note>${esc(t('Add deities to draw the pantheon tree.'))}</p>`;
      }
      const renderBranch = (node, depth) => {
        const domains = (node.domains || []).length
          ? `<div class="lore-domain-list">${node.domains.map(d => `<span class="lore-domain-chip">${esc(d)}</span>`).join('')}</div>`
          : '';
        const children = (node.children || []).length
          ? `<ul class="lore-org-children" role="group">${node.children.map(child => renderBranch(child, depth + 1)).join('')}</ul>`
          : '';
        return `<li class="lore-org-branch" role="treeitem" aria-expanded="true">
          <div class="lore-tree-node${depth === 0 ? ' is-root' : ''}" data-deity-id="${esc(node.id)}">
            <strong class="lore-tree-name">${inline(node.name)}</strong>
            ${node.epithet ? `<span class="lore-tree-epithet">${inline(node.epithet)}</span>` : ''}
            ${domains}
          </div>${children}</li>`;
      };
      const byId = new Map(deities.map(row => [row.id, row.name]));
      const rels = (structured.relationships || []).length
        ? `<div class="lore-tree-relations"><h4>${esc(t('Relationships'))}</h4><ul>${structured.relationships.map(rel => {
          const src = rel.source_name || byId.get(rel.source) || rel.source;
          const dst = rel.target_name || byId.get(rel.target) || rel.target;
          return `<li><strong>${esc(src)}</strong> <span class="lore-rel-verb">${esc(t(rel.relation))}</span> <strong>${esc(dst)}</strong>${rel.note ? ` <small>· ${inline(rel.note)}</small>` : ''}</li>`;
        }).join('')}</ul></div>`
        : '';
      return `<div class="lore-tree-chart is-pantheon" data-structured-view="pantheon"><ul class="lore-org-tree" role="tree" aria-label="${esc(t('Pantheon tree'))}">${roots.map(root => renderBranch(root, 0)).join('')}</ul>${rels}</div>`;
    }

    // faction_chart
    const offices = structured.offices || [];
    const roots = structured.tree || buildTree(offices, 'reports_to');
    if (!roots.length) {
      return `<p class="side-note" data-keep-note>${esc(t('Add ranks and offices to draw the org chart.'))}</p>`;
    }
    const renderOffice = (node, depth) => {
      const children = (node.children || []).length
        ? `<ul class="lore-org-children" role="group">${node.children.map(child => renderOffice(child, depth + 1)).join('')}</ul>`
        : '';
      return `<li class="lore-org-branch" role="treeitem" aria-expanded="true">
        <div class="lore-org-node${depth === 0 ? ' is-root' : ''}" data-office-id="${esc(node.id)}">
          ${node.rank ? `<span class="lore-org-rank">${esc(node.rank)}</span>` : ''}
          <strong class="lore-org-office">${inline(node.office)}</strong>
          ${node.holder ? `<span class="lore-org-holder">${inline(node.holder)}</span>` : ''}
          ${node.note ? `<small class="lore-org-note">${inline(node.note)}</small>` : ''}
        </div>${children}</li>`;
    };
    return `<div class="lore-tree-chart is-faction" data-structured-view="faction_chart"><ul class="lore-org-tree is-org-chart" role="tree" aria-label="${esc(t('Faction org chart'))}">${roots.map(root => renderOffice(root, 0)).join('')}</ul></div>`;
  }

  function searchBlob(structured) {
    if (!structured || !KINDS.includes(structured.kind)) return '';
    const bits = [structured.summary || ''];
    if (structured.kind === 'magic_system') {
      for (const r of structured.sources || []) bits.push(r.name, r.detail);
      for (const r of structured.rules || []) bits.push(r);
      for (const r of structured.costs || []) bits.push(r);
      for (const r of structured.practitioners || []) bits.push(r.name, r.role);
      for (const r of structured.links || []) bits.push(r.name);
    } else if (structured.kind === 'pantheon') {
      for (const d of structured.deities || []) bits.push(d.name, d.epithet, ...(d.domains || []));
      for (const rel of structured.relationships || []) bits.push(rel.relation, rel.note);
    } else if (structured.kind === 'faction_chart') {
      for (const o of structured.offices || []) bits.push(o.rank, o.office, o.holder, o.note);
    }
    return bits.filter(Boolean).join(' ').toLowerCase();
  }

  function createEditor(doc, {
    draft,
    busy = false,
    scopeControl = null,
    tagsInput = null,
    filing = null,
    loadTargets = async () => [],
    onSave = () => {},
    onCancel = () => {},
    onChange = () => {},
  }) {
    const kind = draft.kind;
    const data = draft.data;
    const el = (tag, text, attrs = {}) => {
      const node = doc.createElement(tag);
      if (text !== null && text !== undefined) node.textContent = text;
      for (const [key, value] of Object.entries(attrs)) {
        if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : value);
      }
      return node;
    };
    const field = (label, control) => {
      const wrap = el('label', null, { class: 'lore-catalog-field' });
      wrap.append(el('span', label), control);
      return wrap;
    };

    const headingMap = {
      magic_system: draft.slug ? t('Edit magic system') : t('New magic system'),
      pantheon: draft.slug ? t('Edit pantheon') : t('New pantheon'),
      faction_chart: draft.slug ? t('Edit faction org chart') : t('New faction org chart'),
    };
    const titlePlaceholder = {
      magic_system: t('Tideweaving'),
      pantheon: t('The Twelve Tides'),
      faction_chart: t('The Iron Admiralty'),
    };
    const saveLabel = {
      magic_system: t('Save magic system'),
      pantheon: t('Save pantheon'),
      faction_chart: t('Save faction chart'),
    };

    const section = el('section', null, {
      class: 'lore-catalog-new lore-structured-editor',
      id: 'lore-structured-editor',
      'data-structured-kind': kind,
      'aria-label': headingMap[kind],
    });
    section.append(el('h2', headingMap[kind]));

    const title = el('input', null, {
      type: 'text', id: 'ls-title', maxlength: '120',
      'aria-label': t('Title'), placeholder: titlePlaceholder[kind],
    });
    title.value = draft.title || '';
    title.disabled = busy;
    title.addEventListener('input', () => { draft.title = title.value; onChange(); });

    const summary = el('textarea', null, {
      id: 'ls-summary', rows: '2', maxlength: '2000', 'data-lore-link-input': '',
      'aria-label': t('Summary'), placeholder: t('A short overview; type [[ to link places or peoples…'),
    });
    summary.value = data.summary || '';
    summary.disabled = busy;
    summary.addEventListener('input', () => { data.summary = summary.value; onChange(); });

    section.append(field(t('Title'), title), field(t('Summary'), summary));

    const previewBox = kind !== 'magic_system'
      ? el('div', null, { class: 'lore-structured-preview', id: 'ls-preview' })
      : null;

    function updatePreview() {
      if (!previewBox) return;
      const clean = normalize(kind, data, draft.scope);
      const heading = kind === 'pantheon' ? t('Pantheon tree preview') : t('Org chart preview');
      previewBox.innerHTML = `<h3 class="lore-preview-heading">${escDefault(heading)}</h3>${treeHtml(clean)}`;
    }

    const bodyHost = el('div', null, { class: 'lore-structured-body' });
    section.append(bodyHost);

    function redrawBody() {
      bodyHost.replaceChildren();
      if (kind === 'magic_system') {
        renderMagicBody(bodyHost);
      } else if (kind === 'pantheon') {
        renderPantheonBody(bodyHost);
        updatePreview();
      } else {
        renderFactionBody(bodyHost);
        updatePreview();
      }
    }

    function addButton(label, id, onClick) {
      const btn = el('button', label, { type: 'button', class: 'btn btn-ghost btn-sm', id });
      btn.disabled = busy;
      btn.addEventListener('click', onClick);
      return btn;
    }

    function removeButton(ariaLabel, onClick) {
      const btn = el('button', '×', {
        type: 'button', class: 'btn btn-ghost btn-sm lore-row-remove',
        'aria-label': ariaLabel,
      });
      btn.disabled = busy;
      btn.addEventListener('click', onClick);
      return btn;
    }

    function renderMagicBody(target) {
      // Sources
      const srcFs = el('fieldset', null, { class: 'lore-structured-group' });
      srcFs.append(el('legend', t('Sources')));
      (data.sources || []).forEach((row, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-pair' });
        const name = el('input', null, {
          type: 'text', placeholder: t('Source name (e.g. Tidal leylines)'),
          'aria-label': t('Source {n} name', { n: idx + 1 }),
          'data-ls-source-name': String(idx), 'data-lore-link-input': '',
        });
        name.value = row.name || '';
        name.disabled = busy;
        name.addEventListener('input', () => { row.name = name.value; });
        const detail = el('input', null, {
          type: 'text', placeholder: t('Where power comes from or how it is drawn'),
          'aria-label': t('Source {n} detail', { n: idx + 1 }),
          'data-ls-source-detail': String(idx), 'data-lore-link-input': '',
        });
        detail.value = row.detail || '';
        detail.disabled = busy;
        detail.addEventListener('input', () => { row.detail = detail.value; });
        line.append(name, detail, removeButton(t('Remove source {n}', { n: idx + 1 }), () => {
          data.sources.splice(idx, 1); redrawBody();
        }));
        srcFs.append(line);
      });
      srcFs.append(addButton(t('Add source'), 'ls-add-source', () => {
        data.sources.push({ name: '', detail: '' }); redrawBody();
      }));

      // Rules
      const rulesFs = el('fieldset', null, { class: 'lore-structured-group' });
      rulesFs.append(el('legend', t('Rules')));
      (data.rules || []).forEach((rule, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-single' });
        const input = el('input', null, {
          type: 'text', placeholder: t('A law or constraint of this magic'),
          'aria-label': t('Rule {n}', { n: idx + 1 }),
          'data-ls-rule': String(idx), 'data-lore-link-input': '',
        });
        input.value = rule || '';
        input.disabled = busy;
        input.addEventListener('input', () => { data.rules[idx] = input.value; });
        line.append(input, removeButton(t('Remove rule {n}', { n: idx + 1 }), () => {
          data.rules.splice(idx, 1); redrawBody();
        }));
        rulesFs.append(line);
      });
      rulesFs.append(addButton(t('Add rule'), 'ls-add-rule', () => {
        data.rules.push(''); redrawBody();
      }));

      // Costs and limits
      const costsFs = el('fieldset', null, { class: 'lore-structured-group' });
      costsFs.append(el('legend', t('Costs and limits')));
      (data.costs || []).forEach((cost, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-single' });
        const input = el('input', null, {
          type: 'text', placeholder: t('Price paid or hard limit'),
          'aria-label': t('Cost or limit {n}', { n: idx + 1 }),
          'data-ls-cost': String(idx), 'data-lore-link-input': '',
        });
        input.value = cost || '';
        input.disabled = busy;
        input.addEventListener('input', () => { data.costs[idx] = input.value; });
        line.append(input, removeButton(t('Remove cost {n}', { n: idx + 1 }), () => {
          data.costs.splice(idx, 1); redrawBody();
        }));
        costsFs.append(line);
      });
      costsFs.append(addButton(t('Add cost or limit'), 'ls-add-cost', () => {
        data.costs.push(''); redrawBody();
      }));

      // Practitioners
      const pracFs = el('fieldset', null, { class: 'lore-structured-group' });
      pracFs.append(el('legend', t('Practitioners')));
      (data.practitioners || []).forEach((row, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-pair' });
        const name = el('input', null, {
          type: 'text', placeholder: t('Order, craft or title'),
          'aria-label': t('Practitioner {n} name', { n: idx + 1 }),
          'data-ls-practitioner-name': String(idx), 'data-lore-link-input': '',
        });
        name.value = row.name || '';
        name.disabled = busy;
        name.addEventListener('input', () => { row.name = name.value; });
        const role = el('input', null, {
          type: 'text', placeholder: t('Training, standing or role in society'),
          'aria-label': t('Practitioner {n} role', { n: idx + 1 }),
          'data-ls-practitioner-role': String(idx), 'data-lore-link-input': '',
        });
        role.value = row.role || '';
        role.disabled = busy;
        role.addEventListener('input', () => { row.role = role.value; });
        line.append(name, role, removeButton(t('Remove practitioner {n}', { n: idx + 1 }), () => {
          data.practitioners.splice(idx, 1); redrawBody();
        }));
        pracFs.append(line);
      });
      pracFs.append(addButton(t('Add practitioner'), 'ls-add-practitioner', () => {
        data.practitioners.push({ name: '', role: '' }); redrawBody();
      }));

      target.append(srcFs, rulesFs, costsFs, pracFs);
    }

    function renderPantheonBody(target) {
      const deitiesFs = el('fieldset', null, { class: 'lore-structured-group' });
      deitiesFs.append(el('legend', t('Deities and hierarchy')));
      (data.deities || []).forEach((row, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-deity' });
        const name = el('input', null, {
          type: 'text', placeholder: t('Deity name'),
          'aria-label': t('Deity {n} name', { n: idx + 1 }),
          'data-ls-deity-name': String(idx),
        });
        name.value = row.name || '';
        name.disabled = busy;
        name.addEventListener('input', () => { row.name = name.value; syncParentOptionLabels(); updatePreview(); });

        const domains = el('input', null, {
          type: 'text', placeholder: t('Domains (comma-separated)'),
          'aria-label': t('Deity {n} domains', { n: idx + 1 }),
          'data-ls-deity-domains': String(idx),
        });
        domains.value = Array.isArray(row.domains) ? row.domains.join(', ') : (row.domains || '');
        domains.disabled = busy;
        domains.addEventListener('input', () => { row.domains = cleanDomains(domains.value); updatePreview(); });

        const epithet = el('input', null, {
          type: 'text', placeholder: t('Epithet or title'),
          'aria-label': t('Deity {n} epithet', { n: idx + 1 }),
          'data-ls-deity-epithet': String(idx),
        });
        epithet.value = row.epithet || '';
        epithet.disabled = busy;
        epithet.addEventListener('input', () => { row.epithet = epithet.value; updatePreview(); });

        const parent = el('select', null, {
          'aria-label': t('Parent deity of deity {n}', { n: idx + 1 }),
          'data-ls-deity-parent': String(idx),
        });
        parent.append(el('option', t('Top of pantheon'), { value: '' }));
        for (const other of data.deities || []) {
          if (other.id === row.id) continue;
          parent.append(el('option', other.name || t('Deity ({id})', { id: other.id }), { value: other.id }));
        }
        parent.value = row.parent || '';
        parent.disabled = busy;
        parent.addEventListener('change', () => { row.parent = parent.value; updatePreview(); });

        line.append(name, domains, epithet, parent, removeButton(t('Remove deity {n}', { n: idx + 1 }), () => {
          const removedId = row.id;
          data.deities.splice(idx, 1);
          for (const d of data.deities) if (d.parent === removedId) d.parent = '';
          data.relationships = (data.relationships || []).filter(r => r.source !== removedId && r.target !== removedId);
          redrawBody();
        }));
        deitiesFs.append(line);
      });
      deitiesFs.append(addButton(t('Add deity'), 'ls-add-deity', () => {
        data.deities.push({ id: uid('d'), name: '', domains: [], epithet: '', parent: '' });
        redrawBody();
      }));

      // Relationships
      const relFs = el('fieldset', null, { class: 'lore-structured-group' });
      relFs.append(el('legend', t('Relationships between deities')));
      (data.relationships || []).forEach((rel, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-rel' });
        const makeDeitySelect = (ariaLabel, attr, val, onPick) => {
          const sel = el('select', null, { 'aria-label': ariaLabel, [attr]: String(idx) });
          for (const d of data.deities || []) {
            sel.append(el('option', d.name || t('Deity ({id})', { id: d.id }), { value: d.id }));
          }
          sel.value = val || (data.deities[0]?.id || '');
          sel.disabled = busy;
          sel.addEventListener('change', () => { onPick(sel.value); updatePreview(); });
          return sel;
        };
        const src = makeDeitySelect(t('Relationship {n} first deity', { n: idx + 1 }), 'data-ls-rel-source', rel.source, v => { rel.source = v; });
        const verb = el('select', null, {
          'aria-label': t('Relationship {n} kind', { n: idx + 1 }),
          'data-ls-rel-kind': String(idx),
        });
        for (const kindLabel of PANTHEON_RELATIONS) verb.append(el('option', t(kindLabel), { value: kindLabel }));
        verb.value = rel.relation || PANTHEON_RELATIONS[0];
        verb.disabled = busy;
        verb.addEventListener('change', () => { rel.relation = verb.value; updatePreview(); });
        const dst = makeDeitySelect(t('Relationship {n} second deity', { n: idx + 1 }), 'data-ls-rel-target', rel.target, v => { rel.target = v; });
        const note = el('input', null, {
          type: 'text', placeholder: t('Myth or note'),
          'aria-label': t('Relationship {n} note', { n: idx + 1 }),
          'data-ls-rel-note': String(idx),
        });
        note.value = rel.note || '';
        note.disabled = busy;
        note.addEventListener('input', () => { rel.note = note.value; updatePreview(); });
        line.append(src, verb, dst, note, removeButton(t('Remove relationship {n}', { n: idx + 1 }), () => {
          data.relationships.splice(idx, 1); redrawBody();
        }));
        relFs.append(line);
      });
      relFs.append(addButton(t('Add relationship'), 'ls-add-relationship', () => {
        const ids = (data.deities || []).map(d => d.id);
        data.relationships.push({
          source: ids[0] || '',
          target: ids[1] || ids[0] || '',
          relation: 'rival of',
          note: '',
        });
        redrawBody();
      }));

      target.append(deitiesFs, relFs);

      function syncParentOptionLabels() {
        const byId = new Map((data.deities || []).map(d => [d.id, d.name || t('Deity ({id})', { id: d.id })]));
        target.querySelectorAll?.('select[data-ls-deity-parent], select[data-ls-rel-source], select[data-ls-rel-target]')?.forEach?.(sel => {
          for (const opt of sel.options || []) {
            if (opt.value && byId.has(opt.value)) opt.textContent = byId.get(opt.value);
          }
        });
      }
    }

    function renderFactionBody(target) {
      const fs = el('fieldset', null, { class: 'lore-structured-group' });
      fs.append(el('legend', t('Ranks, offices and holders')));
      (data.offices || []).forEach((row, idx) => {
        const line = el('div', null, { class: 'lore-structured-row is-office' });
        const rank = el('input', null, {
          type: 'text', placeholder: t('Rank (e.g. High Command)'),
          'aria-label': t('Office {n} rank', { n: idx + 1 }),
          'data-ls-office-rank': String(idx),
        });
        rank.value = row.rank || '';
        rank.disabled = busy;
        rank.addEventListener('input', () => { row.rank = rank.value; updatePreview(); });

        const office = el('input', null, {
          type: 'text', placeholder: t('Office title (e.g. First Sea Lord)'),
          'aria-label': t('Office {n} title', { n: idx + 1 }),
          'data-ls-office-title': String(idx),
        });
        office.value = row.office || '';
        office.disabled = busy;
        office.addEventListener('input', () => { row.office = office.value; syncOfficeLabels(); updatePreview(); });

        const holder = el('input', null, {
          type: 'text', placeholder: t('Holder (type [[ to link)'),
          'aria-label': t('Office {n} holder', { n: idx + 1 }),
          'data-ls-office-holder': String(idx), 'data-lore-link-input': '',
        });
        holder.value = row.holder || '';
        holder.disabled = busy;
        holder.addEventListener('input', () => { row.holder = holder.value; updatePreview(); });

        const reports = el('select', null, {
          'aria-label': t('Office {n} reports to', { n: idx + 1 }),
          'data-ls-office-parent': String(idx),
        });
        reports.append(el('option', t('Top of chart'), { value: '' }));
        for (const other of data.offices || []) {
          if (other.id === row.id) continue;
          reports.append(el('option', other.office || other.rank || t('Office ({id})', { id: other.id }), { value: other.id }));
        }
        reports.value = row.reports_to || '';
        reports.disabled = busy;
        reports.addEventListener('change', () => { row.reports_to = reports.value; updatePreview(); });

        line.append(rank, office, holder, reports, removeButton(t('Remove office {n}', { n: idx + 1 }), () => {
          const removedId = row.id;
          data.offices.splice(idx, 1);
          for (const o of data.offices) if (o.reports_to === removedId) o.reports_to = '';
          redrawBody();
        }));
        fs.append(line);
      });
      fs.append(addButton(t('Add office'), 'ls-add-office', () => {
        data.offices.push({ id: uid('o'), rank: '', office: '', holder: '', reports_to: '', note: '' });
        redrawBody();
      }));
      target.append(fs);

      function syncOfficeLabels() {
        const byId = new Map((data.offices || []).map(o => [o.id, o.office || o.rank || t('Office ({id})', { id: o.id })]));
        target.querySelectorAll?.('select[data-ls-office-parent]')?.forEach?.(sel => {
          for (const opt of sel.options || []) {
            if (opt.value && byId.has(opt.value)) opt.textContent = byId.get(opt.value);
          }
        });
      }
    }

    redrawBody();
    if (previewBox) section.append(previewBox);

    if (typeof scopeControl === 'function') {
      const scopeBox = scopeControl({
        label: draft.title || t(KIND_LABELS[kind]),
        scope: draft.scope,
        loadTargets,
        onChange: value => {
          draft.scope = value;
          if (kind === 'magic_system') {
            data.links = (value?.entries || []).map(row => ({
              id: row.id || '', name: row.name || row.id, kind_label: row.kind_label || '',
            }));
          }
        },
        disabled: busy,
        idPrefix: 'ls-scope',
      });
      if (kind === 'magic_system') {
        const legend = scopeBox.querySelector?.('legend');
        if (legend) legend.textContent = t('Links to places and peoples');
      }
      section.append(scopeBox);
    }

    const tags = tagsInput?.(draft.tagsText || '', draft.title || t(KIND_LABELS[kind]), 'ls-tags') || el('input', null, {
      type: 'text', id: 'ls-tags', autocomplete: 'off', maxlength: '600',
      'aria-label': t('Tags'), placeholder: t('arcane, sea-folk, council'),
    });
    tags.value = draft.tagsText || '';
    tags.disabled = busy;
    tags.addEventListener('input', () => { draft.tagsText = tags.value; });
    section.append(field(t('Tags'), tags));
    if (filing) section.append(filing);

    const actions = el('div', null, { class: 'btn-row' });
    const save = el('button', saveLabel[kind], { type: 'button', class: 'btn btn-primary btn-sm', id: 'ls-save' });
    save.disabled = busy;
    save.addEventListener('click', () => onSave(draft, save));
    const cancel = el('button', t('Cancel'), { type: 'button', class: 'btn btn-ghost btn-sm', id: 'ls-cancel' });
    cancel.disabled = busy;
    cancel.addEventListener('click', () => onCancel());
    actions.append(save, cancel);
    section.append(actions);

    return section;
  }

  return {
    KINDS,
    KIND_CATEGORY,
    KIND_LABELS,
    PANTHEON_RELATIONS,
    defaultData,
    normalize,
    renderMarkdown,
    infoboxFields,
    buildTree,
    treeHtml,
    searchBlob,
    createEditor,
  };
}));
