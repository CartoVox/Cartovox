/* CartoVox World facts: a world's records and statistics, in tables.

   One panel on the World map reads GET /api/worlds/{id}/facts (world/
   world_facts.py) and shows it a section at a time -- Land, Water, Climate,
   Peoples, Economy -- each with its headline figures and its tables. Every
   table sorts by any column, every row with a place has Show on map, every
   table downloads as CSV and the whole read as JSON.

   The server sends canonical metric values and a unit kind per column; the
   panel converts them to the author's units (units.js) on screen and in the
   CSV, and re-draws when the units preference changes. The JSON download is
   the read itself, metric, as the server sent it. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldFacts = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const isNode = typeof module !== 'undefined' && module.exports;
  const Helpers = isNode ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  const units = () => (isNode ? require('./units.js') : globalThis.AtlasUnits);
  /* The tables' headings, labels, notes and row words in the reader's
     language, from the messages the server sent beside its English
     (world/ui_text.py sidecars); English as it came. */
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const languageNow = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  // formatting.js loads after this module, so it is looked up when used.
  function escapeHtml(value) {
    return (isNode ? require('./formatting.js') : globalThis.AtlasFormatting).escapeHtml(value);
  }

  /* Rows shown before "Show all": long lists (every settlement, every
     route) stay a click away rather than a scroll of hundreds. */
  const PAGE_ROWS = 25;
  const PLAIN_KINDS = new Set(['text', 'count', 'number', 'percent', 'residents',
    'density-per-km2', 'years', 'measure']);
  // A square mile is 2.589988 km²: a density per km² is that much per sq mi.
  const SQUARE_MILE_KM2 = 2.589988110336;

  function finite(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }

  /* Grouped as the rest of the app groups figures (formatting.js: a
     no-break space between thousands). */
  function grouped(value, digits = 0) {
    return (isNode ? require('./formatting.js') : globalThis.AtlasFormatting).number(Number(value), {
      minimumFractionDigits: 0, maximumFractionDigits: digits }, 'en-US');
  }

  /* An estimate to three figures: 4,809,479 residents reads 4,810,000. */
  function threeFigures(value) {
    if (!finite(value) || value === 0) return value;
    const scale = 10 ** Math.max(0, Math.floor(Math.log10(Math.abs(value))) - 2);
    return Math.round(value / scale) * scale;
  }

  function unitDigits(kind, value) {
    if (kind === 'temperature-c' || kind === 'temperature-delta-c') return 1;
    if (kind === 'volume-km3') return Math.abs(value) >= 100 ? 0 : 2;
    return Math.abs(value) >= 100 ? 0 : 1;
  }

  function kindOf(column, row) {
    return column.kind === 'measure' ? String(row?.value_kind || 'number') : String(column.kind || 'text');
  }

  /* The figure a cell shows, in the author's units. A table writes its
     unit once, in the column heading, and its cells `bare`; a headline
     figure or a record carries its own. */
  function formatValue(kind, value, system, options = {}) {
    if (value === null || value === undefined || value === '') return '';
    if (kind === 'text') return String(value);
    if (!finite(Number(value))) return '';
    const amount = Number(value);
    const bare = options.bare === true;
    if (kind === 'count') return grouped(amount);
    if (kind === 'number') return grouped(amount, 1);
    if (kind === 'percent') return `${grouped(amount, amount < 1 ? 2 : 1)}${bare ? '' : '%'}`;
    if (kind === 'residents') return grouped(threeFigures(amount));
    if (kind === 'years') {
      const shown = grouped(amount, amount < 100 ? 1 : 0);
      return bare ? shown : `${shown} ${amount === 1 ? 'year' : 'years'}`;
    }
    if (kind === 'density-per-km2') {
      const shown = grouped(system === 'imperial' ? amount * SQUARE_MILE_KM2 : amount, 1);
      return bare ? shown : `${shown} / ${system === 'imperial' ? 'sq mi' : 'km²'}`;
    }
    const Units = units();
    if (Units?.DEFINITIONS?.[kind]) {
      const digits = unitDigits(kind, amount);
      return bare ? Units.number(kind, amount, { system, digits })
        : Units.format(kind, amount, { system, digits });
    }
    return grouped(amount, 1);
  }

  /* A note's measures are written by the server as {{length-m:300}}, so a
     threshold in a sentence reads in the author's units too. */
  function prose(text, system) {
    return String(text || '').replace(/\{\{([a-z0-9-]+):(-?[\d.]+)\}\}/g,
      (_match, kind, value) => formatValue(kind, Number(value), system) || value);
  }

  /* The number a CSV cell carries, converted like the screen. */
  function csvNumber(kind, value, system) {
    if (value === null || value === undefined || value === '' || !finite(Number(value))) return '';
    const amount = Number(value);
    if (kind === 'density-per-km2') {
      return Number((system === 'imperial' ? amount * SQUARE_MILE_KM2 : amount).toFixed(2));
    }
    const Units = units();
    if (Units?.DEFINITIONS?.[kind]) {
      const converted = Units.convert(kind, amount, system);
      return Number(converted.toFixed(unitDigits(kind, converted) + 1));
    }
    return amount;
  }

  function unitLabel(kind, system) {
    if (kind === 'density-per-km2') return system === 'imperial' ? 'per sq mi' : 'per km²';
    if (kind === 'percent') return '%';
    if (kind === 'years') return 'years';
    const Units = units();
    return Units?.DEFINITIONS?.[kind] ? Units.unit(kind, system) : '';
  }

  /* Rows ordered by one column; a blank always sorts last. */
  function sortRows(rows, column, descending) {
    const key = column?.key;
    if (!key) return rows.slice();
    const text = column.kind === 'text';
    return rows.map((row, index) => ({ row, index })).sort((a, b) => {
      const left = a.row[key];
      const right = b.row[key];
      const leftBlank = left === null || left === undefined || left === '';
      const rightBlank = right === null || right === undefined || right === '';
      if (leftBlank || rightBlank) return leftBlank === rightBlank ? a.index - b.index : (leftBlank ? 1 : -1);
      let order;
      if (text) order = String(left).localeCompare(String(right), undefined, { numeric: true, sensitivity: 'base' });
      else order = Number(left) - Number(right);
      if (order === 0) return a.index - b.index;
      return descending ? -order : order;
    }).map(item => item.row);
  }

  function csvCell(value) {
    const text = value === null || value === undefined ? '' : String(value);
    return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
  }

  /* A table as CSV in the author's units, with each place's coordinates. */
  function tableCsv(table, system) {
    const columns = (table?.columns || []).filter(column => column.kind !== 'measure');
    const measured = (table?.columns || []).some(column => column.kind === 'measure');
    const withPlace = (table?.rows || []).some(row => finite(row.lat));
    const header = columns.map(column => {
      const unit = unitLabel(column.kind, system);
      return unit ? `${column.label} (${unit})` : column.label;
    });
    if (measured) header.splice(1, 0, 'Value', 'Unit');
    if (withPlace) header.push('Latitude', 'Longitude');
    const lines = [header.map(csvCell).join(',')];
    for (const row of table?.rows || []) {
      const cells = columns.map(column => {
        const value = row[column.key];
        if (column.kind === 'text') return value ?? '';
        if (column.kind === 'residents') return finite(value) ? threeFigures(value) : '';
        return csvNumber(column.kind, value, system);
      });
      if (measured) {
        const measure = (table.columns || []).find(column => column.kind === 'measure');
        const kind = kindOf(measure, row);
        cells.splice(1, 0, csvNumber(kind, row[measure.key], system), unitLabel(kind, system));
      }
      if (withPlace) cells.push(finite(row.lat) ? row.lat : '', finite(row.lon) ? row.lon : '');
      lines.push(cells.map(csvCell).join(','));
    }
    return `${lines.join('\r\n')}\r\n`;
  }

  function createApi(doc, win, inline = null) {
    let initialized = false;
    let version = 0;
    let facts = null;
    let factsWorld = null;
    let previousView = null;
    // The read as the reader's language says it, kept until either changes.
    let said = { facts: null, language: '', view: null };
    let section = 'land';
    let system = null;
    const sorts = new Map();
    const expanded = new Set();
    const appState = () => Helpers.appState();
    const g = name => (typeof win[name] === 'function' ? win[name] : null);
    const el = id => doc.getElementById(id);
    const panel = () => inline || el('world-facts-panel');
    const button = () => el('btn-world-facts');
    const prefix = inline ? 'compendium-world-facts' : 'world-facts';
    const part = name => inline ? inline.querySelector(`#${prefix}-${name}`) : el(`${prefix}-${name}`);
    const factsBody = () => part('body');
    let compendium = null;

    function unitSystem() {
      return system || units()?.current?.() || 'metric';
    }

    function setStatus(text) {
      const status = part('status');
      if (status) status.textContent = text || '';
    }

    function view() {
      if (!facts) return null;
      const language = languageNow();
      if (said.facts !== facts || said.language !== language) said = { facts, language, view: sayAll(facts) };
      return said.view;
    }

    function sectionData() {
      const sections = view()?.sections || [];
      return sections.find(item => item.key === section) || sections[0] || null;
    }

    function sortFor(table) {
      const held = sorts.get(table.key);
      if (held) return held;
      return table.sort ? { key: table.sort.key, descending: table.sort.descending !== false } : null;
    }

    function highlightHtml(item) {
      const value = formatValue(item.kind, item.value, unitSystem());
      if (!value) return '';
      const located = finite(item.lat) && finite(item.lon);
      const inner = `<span class="world-facts-figure">${escapeHtml(value)}</span>
        <span class="world-facts-figure-label">${escapeHtml(item.label)}</span>
        ${item.name ? `<small>${escapeHtml(item.name)}</small>` : ''}`;
      return located
        ? `<li><button type="button" class="world-facts-highlight" data-tip="${escapeHtml(t('Centre the map on this place.'))}" data-facts="focus"
             data-latitude="${item.lat}" data-longitude="${item.lon}"
             data-label="${escapeHtml(item.focus || item.name || item.label)}"
             aria-label="${escapeHtml(item.name ? t('{label}: {value}, {name}. Show on map', { label: item.label, value, name: item.name }) : t('{label}: {value}. Show on map', { label: item.label, value }))}">${inner}</button></li>`
        : `<li><div class="world-facts-highlight">${inner}</div></li>`;
    }

    function tableHtml(table) {
      const columns = table.columns || [];
      const sort = sortFor(table);
      const sortColumn = columns.find(column => column.key === sort?.key) || null;
      const rows = sortColumn ? sortRows(table.rows || [], sortColumn, sort.descending) : (table.rows || []).slice();
      const total = rows.length;
      const shown = expanded.has(table.key) ? rows : rows.slice(0, PAGE_ROWS);
      const located = rows.some(row => finite(row.lat) && finite(row.lon));
      const head = columns.map(column => {
        const active = sortColumn && column.key === sortColumn.key;
        const state = active ? (sort.descending ? 'descending' : 'ascending') : 'none';
        const numeric = !['text'].includes(column.kind);
        const unit = column.kind === 'measure' ? '' : unitLabel(column.kind, unitSystem());
        return `<th scope="col" aria-sort="${state}" class="${numeric ? 'is-number' : ''}">
          <button type="button" data-tip="${escapeHtml(t('Sort this table by {label}; click again to reverse.', { label: column.label }))}" data-facts="sort" data-table="${escapeHtml(table.key)}" data-key="${escapeHtml(column.key)}"
            aria-label="${escapeHtml(unit ? t('Sort by {label} ({unit})', { label: column.label, unit }) : t('Sort by {label}', { label: column.label }))}">${escapeHtml(column.label)}${
              unit ? ` <span class="world-facts-unit">${escapeHtml(unit)}</span>` : ''}<span class="world-facts-sort" aria-hidden="true">${active ? (sort.descending ? '▼' : '▲') : ''}</span></button></th>`;
      }).join('');
      const labels = columns.map(column => {
        const unit = column.kind === 'measure' ? '' : unitLabel(column.kind, unitSystem());
        return unit ? `${column.label} (${unit})` : column.label;
      });
      const body = shown.map(row => {
        const index = (table.rows || []).indexOf(row);
        const cells = columns.map((column, at) => {
          const kind = kindOf(column, row);
          const value = formatValue(kind, row[column.key], unitSystem(), { bare: column.kind !== 'measure' });
          // A narrow drawer lays each row out as a card; the cell's label
          // stands in for its column heading there.
          return `<td class="${kind === 'text' ? '' : 'is-number'}" data-label="${escapeHtml(labels[at])}">${value ? escapeHtml(value) : '<span class="world-facts-blank" aria-label="none" data-i18n-attrs="aria-label">—</span>'}</td>`;
        }).join('');
        const place = finite(row.lat) && finite(row.lon)
          ? `<button type="button" class="world-facts-locate" data-tip="${escapeHtml(t('Centre the map on this place.'))}" data-facts="focus" data-latitude="${row.lat}" data-longitude="${row.lon}"
               data-label="${escapeHtml(row.focus || row[columns[0]?.key] || '')}" data-row="${index}"
               aria-label="${escapeHtml(t('Show {place} on the map', { place: row.focus || row[columns[0]?.key] || t('this place') }))}" data-i18n="Show on map">Show on map</button>`
          : '';
        return `<tr>${cells}${located ? `<td class="world-facts-place">${place}</td>` : ''}</tr>`;
      }).join('');
      const more = total > PAGE_ROWS
        ? `<button type="button" class="world-facts-more" data-tip="Switch between a short preview and every row of this table." data-facts="more" data-table="${escapeHtml(table.key)}">${
          escapeHtml(expanded.has(table.key) ? t('Show the first {count}', { count: PAGE_ROWS }) : t('Show all {count} rows', { count: grouped(total) }))}</button>`
        : '';
      const empty = !total ? `<p class="world-facts-empty">${escapeHtml(prose(table.empty || 'Nothing to list.', unitSystem()))}</p>` : '';
      /* The headings sort a table; laid out as cards it has none, so the
         same choice is offered as a picker (shown only then). */
      const choices = columns.filter(column => column.kind !== 'measure').flatMap(column => {
        const text = column.kind === 'text';
        return [[false, text ? t('A to Z') : t('least first')], [true, text ? t('Z to A') : t('most first')]]
          .map(([descending, words]) => {
            const value = `${column.key}:${descending ? 'down' : 'up'}`;
            const chosen = sortColumn?.key === column.key && Boolean(sort.descending) === descending;
            const label = `${labels[columns.indexOf(column)]}, ${words}`;
            if (inline) {
              return `<button type="button" data-tip="${escapeHtml(t('Sort this table by {label}; click again to reverse.', { label: column.label }))}" data-facts="sort" data-table="${escapeHtml(table.key)}"
                data-key="${escapeHtml(column.key)}" data-way="${descending ? 'down' : 'up'}"
                aria-pressed="${chosen}">${escapeHtml(label)}</button>`;
            }
            return `<option value="${escapeHtml(value)}"${chosen ? ' selected' : ''}>${escapeHtml(label)}</option>`;
          });
      }).join('');
      const sortLabel = escapeHtml(t('Sort {title}', {title: table.title}));
      return `<section class="world-facts-table" data-facts-table="${escapeHtml(table.key)}">
        <header>
          <h4>${escapeHtml(table.title)}<span class="world-facts-count">${total ? grouped(total) : ''}</span></h4>
          ${total ? (inline
            ? `<details class="world-facts-sort-picker"><summary>${sortLabel}</summary><div>${choices}</div></details>`
            : `<select class="world-facts-sort-picker" data-facts-sort-picker data-tip="${escapeHtml(t('Choose a column and a direction to sort this table.'))}" data-table="${escapeHtml(table.key)}"
              aria-label="${sortLabel}">${sortColumn ? '' : '<option value="" selected data-i18n="As listed">As listed</option>'}${choices}</select>`) : ''}
          ${total ? `<button type="button" class="world-facts-download" data-tip="${escapeHtml(t('Download {title} as CSV', {title: table.title}))}" data-facts="csv" data-table="${escapeHtml(table.key)}"
            aria-label="${escapeHtml(t('Download {title} as CSV', { title: table.title }))}">CSV</button>` : ''}
        </header>
        ${table.note ? `<p class="world-facts-note">${escapeHtml(prose(table.note, unitSystem()))}</p>` : ''}
        ${empty || `<div class="world-facts-scroll" tabindex="0" role="region" aria-label="${escapeHtml(table.title)}">
          <table><thead><tr>${head}${located ? '<th scope="col" class="world-facts-place"><span class="sr-only" data-i18n="Map">Map</span></th>' : ''}</tr></thead>
          <tbody>${body}</tbody></table></div>${more}`}
      </section>`;
    }

    function render() {
      const host = factsBody();
      if (!host) return;
      if (!facts) { host.innerHTML = ''; return; }
      const current = sectionData();
      if (current && current.key !== section) section = current.key;
      const tabs = (view().sections || []).map(item => `<button type="button" role="tab"
          id="${prefix}-tab-${escapeHtml(item.key)}" aria-controls="${prefix}-section"
          aria-selected="${item.key === section ? 'true' : 'false'}" tabindex="${item.key === section ? '0' : '-1'}"
          data-tip="${escapeHtml(t('Read the figures and tables for {name}.', {name: item.label}))}" data-facts="section" data-section="${escapeHtml(item.key)}">${escapeHtml(item.label)}</button>`).join('');
      const highlights = (current?.highlights || []).map(highlightHtml).join('');
      const notes = (current?.notes || []).map(note => `<p class="world-facts-note">${escapeHtml(prose(note, unitSystem()))}</p>`).join('');
      host.innerHTML = `
        ${inline ? '' : `<button type="button" class="btn btn-ghost btn-sm" data-facts="return" ${previousView ? '' : 'hidden'}
          data-tip="Return to the previous view in this session.">${escapeHtml(t('Previous map view'))}</button>`}
        <div class="world-facts-bar">
          <div class="world-facts-tabs" role="tablist" aria-label="World facts sections" data-i18n-attrs="aria-label">${tabs}</div>
          <button type="button" class="world-facts-download" data-facts="json" data-tip="Download every World facts table as JSON"
            aria-label="Download every World facts table as JSON" data-i18n-attrs="aria-label" data-i18n="All as JSON">All as JSON</button>
        </div>
        <div id="${prefix}-section" class="world-facts-section" role="tabpanel"
             aria-labelledby="${prefix}-tab-${escapeHtml(section)}">
          ${highlights ? `<ul class="world-facts-highlights">${highlights}</ul>` : ''}
          ${notes ? `<div class="world-facts-notes">${notes}</div>` : ''}
          ${(current?.tables || []).map(tableHtml).join('')}
        </div>`;
      fitTables();
    }

    /* A table wider than the drawer is laid out as cards, a row each, never
       scrolled sideways: a strip that scrolls sideways shows no sign that it
       does, and its headings read as cut off. Measured as tables first, all
       at once, then the ones that do not fit change. */
    function fitTables() {
      const sections = [...(factsBody()?.querySelectorAll('.world-facts-table') || [])];
      sections.forEach(item => item.classList.remove('is-stacked'));
      const wide = sections.filter(item => {
        const scroll = item.querySelector('.world-facts-scroll');
        return scroll && scroll.clientWidth > 0 && scroll.scrollWidth > scroll.clientWidth + 1;
      });
      wide.forEach(item => item.classList.add('is-stacked'));
    }

    async function load() {
      const id = appState().activeWorldId;
      if (id !== previousView?.world) previousView = null;
      if (!id) {
        facts = null;
        factsWorld = null;
        render();
        setStatus(t('Open a saved world to read its facts.'));
        return;
      }
      /* Asked again on every open: the server keeps its reading until a
         saved file changes, so a rebuilt world is measured afresh and an
         unchanged one answers at once. What was shown stays meanwhile. */
      const mine = ++version;
      if (factsWorld !== id) {
        facts = null;
        sorts.clear();
        expanded.clear();
        render();
      }
      setStatus(facts ? '' : t('Measuring this world. A large world takes a second or two.'));
      try {
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/facts`);
        const body = await response.json();
        if (mine !== version || appState().activeWorldId !== id) return;
        if (!response.ok) {
          setStatus(body?.error ? t('The facts could not be read: {reason}', { reason: body.error }) : t('The facts could not be read.'));
          return;
        }
        const unavailable = Helpers.notOnFlatWorld(body);
        facts = unavailable ? null : body;
        factsWorld = id;
        render();
        setStatus(unavailable);
      } catch (_error) {
        if (mine === version) setStatus(t('The facts could not be read. Try again in a moment.'));
      }
    }

    function open() {
      const host = panel();
      if (!host) return;
      host.classList.remove('hidden');
      button()?.setAttribute('aria-pressed', 'true');
      load();
    }

    function close() {
      panel()?.classList.add('hidden');
      button()?.setAttribute('aria-pressed', 'false');
    }

    function toggle() {
      const host = panel();
      if (!host) return;
      if (host.classList.contains('hidden')) open(); else close();
    }

    /* From the Planet card or the command palette: the
       World map first, out of Fullscreen, then the panel. */
    async function openOnMap() {
      if (!appState().activeWorldId) return;
      await g('switchTab')?.('studio');
      const focus = el('btn-focus-map');
      if (focus?.getAttribute('aria-pressed') === 'true') focus.click();
      if (panel()?.classList.contains('hidden')) button()?.click();
      else load();
    }

    /* The Compendium's World reference page stacks this with the charts and
       the physical dossier, so its heading is a section heading (h2); the
       map drawer keeps its own title. The read it starts is returned so the
       page can reveal a chosen section once the tables have settled. */
    function renderCompendium(host, options = {}) {
      if (!compendium) {
        const level = Math.min(6, Math.max(1, Number(options.headingLevel) || 1));
        const article = doc.createElement('article');
        article.id = 'compendium-world-facts';
        article.innerHTML = `
          <h${level} data-i18n="World facts">World facts</h${level}>
          <p id="compendium-world-facts-status" class="side-note" role="status"></p>
          <div id="compendium-world-facts-body" class="world-facts-body"></div>`;
        compendium = {article, view: createApi(doc, win, article), world: null};
        compendium.view.init();
      }
      const world = appState().activeWorldData;
      const {article, view} = compendium;
      if (article.parentElement !== host || compendium.world !== world) {
        host.replaceChildren(article);
        compendium.world = world;
        return view.load();
      }
      return null;
    }

    function tableByKey(key) {
      for (const item of view()?.sections || []) {
        const found = (item.tables || []).find(table => table.key === key);
        if (found) return found;
      }
      return null;
    }

    function fileStem() {
      const name = facts?.world || appState().activeWorldData?.name || 'World';
      return Helpers.safeFilename(`${name} facts`);
    }

    function download(kind, key) {
      if (!facts) return;
      if (kind === 'json') {
        Helpers.saveBlob(new win.Blob([JSON.stringify(facts, null, 2)], { type: 'application/json' }),
          `${fileStem()}.json`, { document: doc, URL: win.URL });
        return;
      }
      const table = tableByKey(key);
      if (!table) return;
      Helpers.saveBlob(new win.Blob([tableCsv(table, unitSystem())], { type: 'text/csv' }),
        `${fileStem()} - ${Helpers.safeFilename(table.title)}.csv`, { document: doc, URL: win.URL });
    }

    function onAction(event) {
      const control = event.target.closest?.('[data-facts]');
      if (!control || !panel()?.contains(control)) return;
      const kind = control.getAttribute('data-facts');
      if (kind === 'section') {
        section = control.dataset.section || section;
        render();
        el(`${prefix}-tab-${section}`)?.focus();
      } else if (kind === 'sort') {
        const table = tableByKey(control.dataset.table);
        const column = table?.columns?.find(item => item.key === control.dataset.key);
        if (!table || !column) return;
        const current = sortFor(table);
        const way = control.dataset.way;
        const descending = way ? way === 'down'
          : current?.key === column.key ? !current.descending : column.kind !== 'text';
        sorts.set(table.key, { key: column.key, descending });
        render();
        const refreshed = panel()?.querySelector(`[data-facts-table="${table.key}"]`);
        if (way) refreshed?.querySelector('.world-facts-sort-picker > summary')?.focus();
        else refreshed?.querySelector(`[data-facts="sort"][data-key="${column.key}"]`)?.focus();
      } else if (kind === 'more') {
        const key = control.dataset.table;
        if (expanded.has(key)) expanded.delete(key); else expanded.add(key);
        render();
      } else if (kind === 'csv' || kind === 'json') {
        download(kind, control.dataset.table);
      } else if (kind === 'return' && previousView?.world === appState().activeWorldId) {
        const { zoom, pan, source } = previousView;
        previousView = null;
        control.hidden = true;
        appState().mapZoom = zoom;
        appState().mapPan = pan;
        g('clampPan')?.();
        g('updateMapTransform')?.({ clearMarker: true });
        if (source.isConnected) source.focus();
        else panel()?.querySelector('[aria-selected="true"]')?.focus();
      } else if (kind === 'focus') {
        const latitude = Number(control.dataset.latitude);
        const longitude = Number(control.dataset.longitude);
        if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return;
        if (!inline && !win.AtlasContinentMaps?.instance?.isOpen?.()) {
          const state = appState();
          previousView ??= { world: state.activeWorldId, zoom: state.mapZoom, pan: { ...state.mapPan } };
          previousView.source = control;
          const back = panel()?.querySelector('[data-facts="return"]');
          if (back) {
            back.hidden = false;
            control.after(back);
          }
        }
        g('focusWorldMapCoordinate')?.(latitude, longitude, appState().activeLayer || 'relief', false,
          { label: control.dataset.label || 'World facts', glyph: '◆' });
      }
    }

    function onKey(event) {
      const tab = event.target.closest?.('[role="tab"][data-facts="section"]');
      if (!tab || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      const keys = (view()?.sections || []).map(item => item.key);
      const at = keys.indexOf(section);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? keys.length - 1
        : (at + (event.key === 'ArrowRight' ? 1 : -1) + keys.length) % keys.length;
      event.preventDefault();
      section = keys[next];
      render();
      el(`${prefix}-tab-${section}`)?.focus();
    }

    function init() {
      if (initialized) return;
      const host = panel();
      const toggleButton = button();
      if (!host || (!inline && !toggleButton)) return;
      initialized = true;
      if (!inline) {
        toggleButton.addEventListener('click', toggle);
        el('btn-close-world-facts')?.addEventListener('click', close);
        doc.addEventListener('click', event => {
          if (event.target.closest?.('[data-open-world-facts]')) openOnMap();
        });
        // The map swallows pointer events for panning. Keep the panel's own.
        ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
          host.addEventListener(type, event => event.stopPropagation());
        });
      }
      host.addEventListener('click', onAction);
      host.addEventListener('keydown', onKey);
      host.addEventListener('change', event => {
        const picker = event.target.closest?.('[data-facts-sort-picker]');
        if (!picker || !picker.value) return;
        const [key, way] = picker.value.split(':');
        sorts.set(picker.dataset.table, { key, descending: way === 'down' });
        render();
        panel()?.querySelector(`[data-facts-sort-picker][data-table="${picker.dataset.table}"]`)?.focus();
      });
      /* The drawer's width changes with the window and the layout: refit. */
      if (typeof win.ResizeObserver === 'function') {
        let frame = 0;
        new win.ResizeObserver(() => {
          if (frame) return;
          frame = win.requestAnimationFrame(() => { frame = 0; if (!host.classList.contains('hidden')) fitTables(); });
        }).observe(host);
      }
      win.addEventListener?.('atlas:preferences-changed', event => {
        const next = event.detail?.preferences?.appearance?.units;
        system = units()?.normalizeSystem?.(next) || null;
        if (!host.classList.contains('hidden')) render();
      });
      win.addEventListener?.('atlas:interface-language-changed', () => {
        if (!host.classList.contains('hidden')) render();
      });
    }

    return Object.freeze({ init, open, close, toggle, load, render, openOnMap, renderCompendium });
  }

  const api = { create: createApi, formatValue, prose, sortRows, tableCsv, threeFigures, PAGE_ROWS, PLAIN_KINDS };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
