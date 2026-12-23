/*
 * CartoVox gazetteer.
 *
 * The world's own dossier for any named thing: how the manuscript panel and
 * the Compendium tab search the gazetteer index, resolve a bare name to an entry,
 * and render a dossier. The pure helpers take every dependency as an
 * argument; `create` owns the Compendium tab's Gazetteer view.
 */
(function attachAtlasGazetteer(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasGazetteer = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function gazetteerModule() {
  'use strict';
  const Units = typeof module !== 'undefined' && module.exports
    ? require('./units.js') : globalThis.AtlasUnits;
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const Projection = typeof module !== 'undefined' && module.exports
    ? require('./map-projection.js') : globalThis.AtlasMapProjection;
  const HOME_PROJECTION = 'equal-earth';

  const GROUPS = Object.freeze([
    ['', 'All'], ['places', 'Places'], ['peoples', 'Peoples'], ['lands', 'Lands'],
    ['waters', 'Waters'], ['lore', 'Your lore'], ['pages', 'Pages'],
  ]);
  const PAGE_KIND_PRIORITY = Object.freeze({
    realms: 0, cities: 1, places_of_power: 2, cultures: 3, religions: 4,
    novels: 5, '': 6, geography: 7, lands: 8,
  });
  /* A fact the simulation measured, or worked out from what it measured, is
     the unmarked default: a dossier is mostly measurements, and a badge on
     every one of them (33 on a capital) buried the few that matter. What
     CartoVox suggested and what the author made canon are marked, in the
     shared words (shared-helpers.js PROVENANCE), and the dossier's first
     line says so. A prompt is not a provenance; it keeps its own word. */
  const PROVENANCE = Helpers.PROVENANCE;
  const STATUS_BADGES = Object.freeze({
    modelled: PROVENANCE.modelled,
    suggestion: PROVENANCE.suggested, authored: PROVENANCE.canon, prompt: 'prompt',
  });
  /* A dossier's sentences in the reader's language, from the messages the
     server sent beside its English (world/ui_text.py sidecars). */
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  /* An index row's line in the reader's language: a realm's "capital …"
     carries its message beside the English the search reads. */
  const factValue = fact => globalThis.AtlasInterfaceLanguage?.blazon?.(fact, fact.value) ?? fact.value;
  const subtitleOf = row => (row?.i18n ? sayAll(row).subtitle : row?.subtitle) || '';
  /* The panel's own words in the reader's language (web/interface-language.js). */
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{([A-Za-z][A-Za-z0-9_]*)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* A dossier lists its sections under the key from this many on. */
  const JUMP_FROM = 8;
  const FIGURE_RE = /^(?:(?:[0-9]{2}_[a-z0-9_]+|arms\/[A-Za-z0-9_-]+)\.png|(?:plates|city_plans)\/[A-Za-z0-9_.-]+\.(?:png|webp))$/;

  function pageKindRank(kind) {
    const rank = PAGE_KIND_PRIORITY[String(kind || '')];
    return Number.isFinite(rank) ? rank : 6;
  }

  function encodePath(path) {
    return String(path || '').split('/').map(encodeURIComponent).join('/');
  }

  /* A realm's arms (world/heraldry.py): shown with the dossier, never inserted. */
  const ARMS_RE = /^arms\/[A-Za-z0-9_-]+\.svg$/;
  /* A realm's flag (world/flags.py): shown with the dossier, never inserted. */
  const FLAG_RE = /^flags\/[A-Za-z0-9_-]+\.svg$/;
  /* A picture an imported page of the author's lore carries
     (world/lore_import.py attachment_list): its gallery. */
  const LORE_PICTURE_RE = /^codex\/Imported lore\/lore-[a-f0-9]{32}\/attachments\/[^/\\]+\.(?:png|jpe?g|gif|webp)$/i;
  /* A picture attached to a page written in CartoVox (world/lore_attachments.py). */
  const NOTE_PICTURE_RE = /^codex\/Lore attachments\/[A-Za-z0-9][A-Za-z0-9_.-]*\/[^/\\]+\.(?:png|jpe?g|gif|webp)$/i;
  /* The night sky's chart, or one constellation picked out on its
     hemisphere (world/star_chart.py), drawn as the night sky. */
  const STAR_CHART_RE = /^star-chart:(north|south|both)(?::([A-Za-z0-9_-]{1,24}))?$/;
  function onBody(url, ringId) {
    return url && ringId ? `${url}${url.includes('?') ? '&' : '?'}ring=${encodeURIComponent(ringId)}` : url;
  }

  function figureUrl(worldId, path) {
    const clean = String(path || '').trim();
    const chart = STAR_CHART_RE.exec(clean);
    if (worldId && chart) {
      const query = new URLSearchParams({ kind: chart[1], format: 'svg', style: 'night' });
      if (chart[2]) query.set('figure', chart[2]);
      const lang = globalThis.__atlasInterfaceLanguage?.language?.();
      if (lang) query.set('lang', lang);
      return `/api/worlds/${encodeURIComponent(worldId)}/star-chart?${query}`;
    }
    if (!worldId || clean.includes('..')
        || !(FIGURE_RE.test(clean) || ARMS_RE.test(clean) || FLAG_RE.test(clean) || LORE_PICTURE_RE.test(clean) || NOTE_PICTURE_RE.test(clean))) return null;
    return `/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(String(path).trim())}`;
  }

  /* A file kept with a page of the author's lore, imported or written. */
  function loreFileUrl(worldId, path) {
    const clean = String(path || '').trim();
    if (!worldId || clean.includes('..') || !/^codex\/(?:Imported lore\/lore-[a-f0-9]{32}\/attachments|Lore attachments\/[A-Za-z0-9][A-Za-z0-9_.-]*)\/[^/\\]+$/.test(clean)) return null;
    return `/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(clean)}`;
  }

  /* A tongue's script sheet or the tree of tongues (GET tongues/figure),
     drawn in the reader's language. */
  function tongueFigureUrl(worldId, kind, tongue) {
    if (!worldId || !tongue || !['script', 'tree'].includes(kind)) return null;
    const language = globalThis.AtlasInterfaceLanguage?.language?.() || 'en';
    return `/api/worlds/${encodeURIComponent(worldId)}/tongues/figure?tongue=${encodeURIComponent(tongue)}`
      + `&kind=${kind}&lang=${encodeURIComponent(language)}`;
  }

  /* "Say it in…": an English line said in a saved world's tongue, word for
     word (GET tongues/say), with how it sounds and the line written in the
     tongue's script (GET tongues/figure kind=line). ``insert`` places the
     script as a chapter figure when a chapter is open. */
  async function sayInTongue({ worldId, ringId, button, insert = null, escapeHtml: escape }) {
    const section = button?.closest?.('[data-ms-section="say"]');
    const field = section?.querySelector?.('[data-tongue-say-text]');
    const result = section?.querySelector?.('[data-tongue-say-result]');
    const tongue = section?.querySelector?.('[data-tongue-say]')?.dataset?.tongueSay;
    const text = String(field?.value || '').trim();
    if (!worldId || !tongue || !result) return null;
    const esc = escape || (value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])));
    if (!text) { result.innerHTML = `<p class="side-note">${esc(t('Type a line to say in the tongue.'))}</p>`; return null; }
    const query = `tongue=${encodeURIComponent(tongue)}&text=${encodeURIComponent(text)}`
      + (ringId ? `&ring=${encodeURIComponent(ringId)}` : '');
    const base = `/api/worlds/${encodeURIComponent(worldId)}/tongues`;
    const asFigure = button.dataset.tongueSayGo === 'figure';
    // Busy, not disabled: a disabled button drops the keyboard's focus.
    if (button.getAttribute('aria-busy') === 'true') return null;
    button.setAttribute('aria-busy', 'true');
    try {
      const response = await fetch(`${base}/say?${query}${asFigure ? '&figure=1' : ''}`);
      const body = await response.json().catch(() => ({}));
      if (!response.ok) { result.innerHTML = `<p class="side-note is-error">${esc(body.error || t('The line could not be said.'))}</p>`; return null; }
      if (asFigure) { insert?.(body.path, body.caption); return body; }
      const orders = { SVO: t('Subject, verb, object'), SOV: t('Subject, object, verb'), VSO: t('Verb, subject, object') };
      const words = (body.words || []).map(row => `<li><span>${esc(row.english)}</span> <strong data-i18n-ignore>${esc(row.word)}</strong>${row.name ? ` <small>${esc(t('a name, kept as written'))}</small>` : row.root ? ` <small>${esc(t('the tongue’s own root'))}</small>` : ` <small>${esc(t('invented'))}</small>`}</li>`).join('');
      const svg = `${base}/figure?${query}&kind=line`;
      const speaker = globalThis.CartoVoxTongueVoice?.buttonHtml?.({ text: body.line, tongue }) || '';
      result.innerHTML = `<p class="tongue-say-line"><strong data-i18n-ignore>${esc(body.line)}</strong>${speaker}</p>
        <p class="side-note">${esc(t('Said: {sound}', { sound: body.say }))}</p>
        <p class="side-note">${esc(t('Word order: {order}', { order: orders[body.word_order] || body.word_order }))}${body.order_chosen ? '' : ` ${esc(t('(drawn from the tongue; an author’s tongue can choose it beside its grammar notes)'))}`}${body.ordered ? '' : ` ${esc(t('No verb was found, so the English order is kept.'))}`}</p>
        <ul class="tongue-say-words">${words}</ul>
        <figure class="ms-figure ms-tongue-figure"><img src="${esc(svg)}" alt="${esc(t('{line} in the tongue’s script', { line: body.line }))}" loading="lazy">
          <figcaption><a class="btn btn-ghost btn-sm" href="${esc(svg)}" download="${esc(`${body.label || 'tongue'}-line.svg`)}" data-i18n="Download SVG">Download SVG</a>${insert ? ` <button type="button" class="btn btn-ghost btn-sm" data-tongue-say-go="figure" data-tip="Insert the written line into the manuscript as a figure." data-i18n="Insert figure">Insert figure</button>` : ''}</figcaption></figure>`;
      return body;
    } catch (error) {
      result.innerHTML = `<p class="side-note is-error">${esc(error.message || t('The line could not be said.'))}</p>`;
      return null;
    } finally {
      button.removeAttribute('aria-busy');
    }
  }

  /* A region world's own towns and divisions lead: they are the places a
     writer of that region names, not the host planet's. */
  const GAZETTEER_RANK = Object.freeze({
    regionplaces: -1, regiondivisions: -1, cityplaces: 3,
    cities: 0, realms: 1, continents: 2, ranges: 2, rivers: 2, powers: 2, built: 2,
    cultures: 3, tongues: 3, deserts: 3, lakes: 3, oceans: 3, waters: 3,
    biomes: 4, lands: 5, world: 1,
  });

  // A type query should find the thing itself before unrelated places whose
  // names happen to contain that word. Exact names still lead every search.
  const FEATURE_QUERIES = Object.freeze({
    fjord: ['fjord', 'fjords', 'fjord coast', 'sea loch'],
    estuary: ['estuary', 'estuaries', 'firth'],
    ria: ['ria', 'rias', 'drowned valley'],
    reef: ['reef', 'reefs', 'coral reef'],
    barrier: ['barrier', 'barriers', 'barrier island', 'barrier islands'],
    lagoon: ['lagoon', 'lagoons'], spit: ['spit', 'spits'],
    atoll: ['atoll', 'atolls'], cay: ['cay', 'cays'],
    capital: ['capital', 'capitals'], town: ['town', 'towns'],
    city: ['city', 'cities'], river: ['river', 'rivers'],
    lake: ['lake', 'lakes'], ocean: ['ocean', 'oceans'],
    desert: ['desert', 'deserts'], range: ['range', 'ranges', 'mountain range'],
  });
  const KIND_TYPES = Object.freeze({ rivers: 'river', lakes: 'lake', oceans: 'ocean',
    deserts: 'desert', ranges: 'range' });

  /* Named things in the world, then vault pages that are not one of them.
     `group` narrows to a gazetteer group; 'pages' keeps only vault pages. */
  function searchWorld(gazetteer, targets, query, group = '', limit = 14) {
    const needle = String(query || '').trim().toLowerCase();
    const intent = Object.keys(FEATURE_QUERIES).find(key => FEATURE_QUERIES[key].includes(needle));
    const scoreOf = (name, extra, featureType = '', featureTerms = []) => {
      if (!needle) return 5;
      if (name === needle) return 0;
      if (intent && featureType === intent) return 1;
      if (featureTerms.some(term => String(term).toLowerCase() === needle)) return 1.5;
      if (name.startsWith(needle)) return 2;
      if (name.includes(needle)) return 3;
      if (extra && extra.includes(needle)) return 4;
      return -1;
    };
    const rows = [];
    const seen = new Set();
    const fold = value => String(value || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
    for (const entry of gazetteer?.entries || []) {
      seen.add(fold(entry.name));
      if (entry.kind === 'lands') seen.add(String(entry.id).slice('lands:'.length));
    }
    if (group !== 'pages') {
      for (const entry of gazetteer?.entries || []) {
        if (group && entry.group !== group) continue;
        const name = String(entry.name || '').toLowerCase();
        const subtype = String(entry.subtitle || '').split(' · ')[0].trim().toLowerCase();
        const type = entry.feature_kind || KIND_TYPES[entry.kind]
          || (['cities', 'coasts'].includes(entry.kind) ? subtype.replaceAll(' ', '_') : '');
        const featureType = ['barrier_reef', 'fringing_reef'].includes(type) ? 'reef' : type;
        const extraSearch = [entry.search || '', entry.ring_name || ''].filter(Boolean).join(' ').toLowerCase();
        const score = scoreOf(name, extraSearch, featureType,
          entry.feature_terms || []);
        if (score < 0) continue;
        rows.push({ score, rank: (GAZETTEER_RANK[entry.kind] ?? 5) * 10 + (entry.rank || 0), row: {
          title: entry.name, subtitle: subtitleOf(entry), label: entry.kind_label || '',
          ringId: entry.ring_id || '', ringName: entry.ring_name || '',
          gazetteerId: entry.id, path: entry.page || '',
        } });
      }
    }
    if (!group || group === 'pages') {
      for (const target of targets || []) {
        const title = String(target.title || '').toLowerCase();
        const phys = /\(((?:phys|own)_[0-9]+)\)$/.exec(title);
        if (seen.has(fold(title.replace(/\s*\((?:phys|own)_[0-9]+\)$/, ''))) || (phys && seen.has(phys[1]))) continue;
        const score = scoreOf(title, '');
        if (score < 0) continue;
        rows.push({ score, rank: 60 + pageKindRank(target.kind), row: {
          title: target.title, subtitle: '', label: target.label || 'Page',
          gazetteerId: null, path: target.path,
        } });
      }
    }
    rows.sort((a, b) => a.score - b.score || a.rank - b.rank
      || a.row.title.localeCompare(b.row.title));
    return rows.slice(0, limit).map(item => item.row);
  }

  /* The gazetteer id a page title answers to, from a loaded index. */
  function gazetteerIdFor(gazetteer, title, ringId = null) {
    const wanted = String(title || '').split('|')[0].split('#')[0].trim().toLowerCase()
      .replace(/\.md$/, '').replace(/^.*\//, '');
    if (!wanted) return null;
    const phys = /\(((?:phys|own)_[0-9]+)\)$/.exec(wanted);
    const bare = wanted.replace(/\s*\((?:phys|own)_[0-9]+\)$/, '');
    let best = null;
    let named = null;
    for (const entry of gazetteer?.entries || []) {
      const local = Boolean(ringId && entry.ring_id === ringId);
      if (phys && (entry.id === `lands:${phys[1]}` || (local && sheetEntryId(entry.id) === `lands:${phys[1]}`))) return entry.id;
      if (String(entry.name || '').toLowerCase() !== bare) {
        // A character's other names answer a link too, after every real name.
        if ((!named || (local && !named.local)) && (entry.aliases || []).some(alias => String(alias).toLowerCase() === bare)) {
          named = { id: entry.id, local };
        }
        continue;
      }
      const rank = GAZETTEER_RANK[entry.kind] ?? 5;
      if (!best || (local && !best.local) || (local === best.local && rank < best.rank)) {
        best = { rank, id: entry.id, local };
      }
    }
    return best?.id || named?.id || null;
  }


  const hasPageEditor = dossier => ['cities', 'realms', 'tongues'].includes(dossier?.kind);

  function addSectionEdits(host, dossier) {
    if (!hasPageEditor(dossier)) return;
    for (const section of host?.querySelectorAll?.('[data-ms-section], .gazetteer-infobox') || []) {
      const button = section.ownerDocument.createElement('button');
      button.type = 'button';
      button.className = 'btn btn-ghost btn-sm dossier-section-edit';
      button.dataset.dossierEdit = dossier.id;
      button.dataset.section = section.dataset.msSection || dossier.sections[0]?.id || '';
      button.textContent = t('Edit all fields');
      section.append(button);
    }
  }

  /* HTML for a dossier and its surroundings. `escapeHtml` is the host's
     escaper; `figureSrc` maps a figure path to a URL or null. */
  function renderers({ escapeHtml, worldId, figureSrc = () => null, tongueFigureSrc = () => null, fileSrc = () => null,
                      canInsertFigure = false, openAll = false, canAddCharacter = false, canRoll = false } = {}) {
    const esc = escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));

    /* A speaker that says a name aloud in its tongue (web/tongue-voice.js);
       '' before that file has loaded or when there is nothing to say. */
    const voiceHtml = options => globalThis.CartoVoxTongueVoice?.buttonHtml?.(options) || '';
    /* The tongue a tongue's own page speaks. */
    const pageTongue = dossier => (dossier?.kind === 'tongues' ? (dossier.tongue_figures || [])[0]?.tongue || '' : '');
    /* The dossier's name said aloud: a tongue's page in the tongue, a
       character in the tongue their page names (or their realm's), any
       other named thing by the pronunciation its name record holds. */
    function nameVoiceHtml(dossier) {
      if (!dossier?.name) return '';
      if (dossier.kind === 'tongues') return voiceHtml({ text: dossier.name, tongue: pageTongue(dossier) });
      if (dossier.kind === 'characters') {
        const naming = dossier.naming || {};
        return voiceHtml({ text: dossier.name, tongue: naming.tongue || naming.culture_tongue || '', realm: naming.realm || '' });
      }
      const say = dossier.pronunciation || {};
      if (!say.ipa && !say.language) return '';
      return voiceHtml({ text: dossier.name, tongue: say.language || '', ipa: say.ipa || '' });
    }

    function badgeHtml(status, statuses) {
      const word = STATUS_BADGES[status] && t(STATUS_BADGES[status]);
      if (!word) return '';
      const title = t(statuses?.[status] || '');
      return ` <span class="ms-badge ms-badge-${esc(status)}" title="${esc(title)}">${esc(word)}</span>`;
    }

    /* ``tongue``, for a phrasebook, puts a speaker beside each phrase. */
    function factsHtml(facts, statuses, tongue = '') {
      if (!facts?.length) return '';
      const voice = fact => (tongue && typeof fact.value === 'string' ? voiceHtml({ text: fact.value, tongue }) : '');
      return `<dl class="ms-facts">${facts.map(fact => `<div class="ms-fact"><dt>${esc(fact.label)}</dt><dd>${esc(factValue(fact))}${voice(fact)}${badgeHtml(fact.status, statuses)}${fact.note ? `<small>${esc(fact.note)}</small>` : ''}</dd></div>`).join('')}</dl>`;
    }

    function itemsHtml(items, statuses) {
      if (!items?.length) return '';
      return `<ul class="ms-items">${items.map(item => {
        if (typeof item === 'string') return `<li>${esc(item)}</li>`;
        // A Chronicle event opens there, at its year (world/gazetteer.py _chronicle_section).
        const title = item.chronicle_event
          ? `<button type="button" class="ms-item-chronicle" data-gazetteer-chronicle="${esc(item.chronicle_event)}" data-chronicle-branch="${esc(item.chronicle_branch || 'canon')}" title="${esc(t('Open this event in the Chronicle'))}">${esc(item.title || '')}</button>`
          : `<strong>${esc(item.title || '')}</strong>`;
        return `<li class="ms-item ms-item-${esc(item.kind || 'note')}">${title}${item.age ? ` <span class="ms-item-age">(${esc(item.age)})</span>` : ''}${badgeHtml(item.status, statuses)}${item.text ? `<span>${esc(item.text)}</span>` : ''}${item.question ? `<em>${esc(item.question)}</em>` : ''}${item.evidence ? `<small>${esc(item.evidence)}</small>` : ''}</li>`;
      }).join('')}</ul>`;
    }

    function inlineLinksHtml(text) {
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

    function structuredHtml(structured) {
      if (!structured) return '';
      const body = globalThis.AtlasLoreStructured?.treeHtml?.(structured, { escapeHtml: esc, inlineLinksHtml }) || '';
      if (!body) return '';
      const heading = structured.kind === 'pantheon' ? t('Pantheon tree')
        : structured.kind === 'faction_chart' ? t('Faction org chart')
          : t('Magic system');
      return `<details class="ms-section" data-ms-section="structured" open><summary>${esc(heading)}${badgeHtml('authored', { authored: t('Written by you') })}</summary>${body}</details>`;
    }

    function sectionHtml(section, statuses, open, tongue = '') {
      if (!section) return '';
      const paragraphs = (section.paragraphs || []).map(text =>
        `<p>${section.id === 'lore-text' ? inlineLinksHtml(text) : esc(text)}</p>`).join('');
      const said = section.id === 'phrasebook' ? tongue : '';
      return `<details class="ms-section" data-ms-section="${esc(section.id)}"${open ? ' open' : ''}><summary>${esc(section.title)}${section.status ? badgeHtml(section.status, statuses) : ''}</summary>${paragraphs}${factsHtml(section.facts, statuses, said)}${itemsHtml(section.items, statuses)}</details>`;
    }

    function seasonsHtml(seasons) {
      if (!seasons?.length) return '';
      const rows = seasons.map(row => {
        const local = row.local_label && row.local_label !== String(row.label || '').toLowerCase()
          ? ` <small>${esc(row.local_label)}</small>` : '';
        const notes = (row.notes || []).length
          ? `<tr class="ms-season-notes"><td colspan="5">${esc(row.notes.join('; '))}</td></tr>` : '';
        return `<tr><th>${esc(row.label)}${local}</th><td>${Units.format('temperature-c', row.temperature_c, { digits: 0 })}</td><td>${Units.format('precipitation-mm', row.rain_mm)}</td><td>${row.daylight_hours == null ? '—' : `${row.daylight_hours} h`}</td><td>${esc(row.wind_from || '—')}</td></tr>${notes}`;
      }).join('');
      return `<details class="ms-section" data-ms-section="year" open><summary data-i18n="A year here">A year here</summary><table class="ms-seasons"><thead><tr><th>${esc(t('Season'))}</th><th>${esc(t('Temp'))}</th><th>${esc(t('Rain'))}</th><th>${esc(t('Daylight'))}</th><th>${esc(t('Wind'))}</th></tr></thead><tbody>${rows}</tbody></table>${seasons.length < 2 ? '' : `<p class="ms-note" data-i18n="Season names follow the northern calendar; the small label is the local season. Daylight is the length of the day at the solstice or equinox that names the season.">Season names follow the northern calendar; the small label is the local season. Daylight is the length of the day at the solstice or equinox that names the season.</p>`}</details>`;
    }

    function sensesHtml(senses, authored, statuses) {
      const keys = ['sight', 'sound', 'smell', 'touch', 'living'].filter(key => senses?.[key]?.length);
      if (!keys.length) return '';
      const words = { sight: t('sight'), sound: t('sound'), smell: t('smell'), touch: t('touch'), living: t('living') };
      const badge = authored ? '' : ' <span class="ms-badge ms-badge-prompt" data-i18n="prompt">prompt</span>';
      return `<details class="ms-section" data-ms-section="senses" open><summary>${esc(t('On the page'))}${badge}</summary><ul class="ms-senses">${keys.map(key => senses[key].map((text, i) => `<li><b>${esc(words[key])}</b> ${esc(text)}${authored ? badgeHtml(authored[key]?.includes(i) ? 'authored' : 'prompt', statuses) : ''}</li>`).join('')).join('')}</ul></details>`;
    }

    function chipHtml(row, note) {
      return `<button type="button" class="ms-chip" data-gazetteer-id="${esc(row.id)}">${esc(row.name || row.id)}${note ? `<small>${esc(note)}</small>` : ''}</button>`;
    }

    function neighboursHtml(neighbours) {
      if (!neighbours?.length) return '';
      const rows = neighbours.map(row => {
        const travel = (row.travel || []).map(trip => t('{days} d {mode}', { days: trip.days, mode: trip.label })).join(', ');
        const via = row.route ? ` · ${t('by {route}', { route: t(String(row.route.kind)) })}${row.route.length_km ? ` (${Math.round(row.route.length_km)} km)` : ''}` : '';
        return `<li>${chipHtml(row, '')}<span>${esc(row.tier || '')}${row.realm ? `, ${esc(row.realm)}` : ''} · ${row.distance_km} km ${esc(row.bearing || '')}${via}</span>${travel ? `<small>${esc(travel)}</small>` : ''}</li>`;
      }).join('');
      return `<details class="ms-section" data-ms-section="roads" open><summary data-i18n="Roads out">Roads out</summary><ul class="ms-neigh">${rows}</ul><p class="ms-note" data-i18n="Days are straight-line estimates; Travel routes the real ground.">Days are straight-line estimates; Travel routes the real ground.</p></details>`;
    }

    function chipsSectionHtml(id, title, rows, noteOf, open) {
      if (!rows?.length) return '';
      return `<details class="ms-section" data-ms-section="${esc(id)}"${open ? ' open' : ''}><summary>${esc(title)}</summary><div class="ms-chips">${rows.map(row => chipHtml(row, noteOf(row))).join('')}</div></details>`;
    }

    /* The author's roll tables for this page (world/gazetteer.py
       _roll_tables): rolled where they stand where the page can roll, and a
       realm or biome without a rumours table offers to make one. */
    function rollTablesHtml(dossier) {
      const tables = dossier.roll_tables || [];
      const scope = canRoll ? dossier.roll_table_scope : null;
      const makes = scope && !tables.some(row => row.kind === 'rumours');
      if (!tables.length && !makes) return '';
      const rows = tables.map(row => {
        const count = row.entries.length === 1 ? t('1 result') : t('{count} results', { count: row.entries.length });
        const roll = canRoll ? ` <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-roll="${esc(row.id)}" aria-label="${esc(t('Roll on {title}', { title: row.title }))}">${esc(t('Roll'))}</button>` : '';
        return `<li class="ms-roll-table"><strong>${esc(row.title)}</strong> <small>${esc(count)}</small>${roll}${canRoll ? `<span class="ms-roll-result" data-roll-result="${esc(row.id)}" aria-live="polite"></span>` : ''}</li>`;
      }).join('');
      const make = makes ? `<p class="ms-roll-make"><button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="make-rumours">${esc(t('Make a rumours table'))}</button> <span data-roll-table-status role="status"></span></p>` : '';
      return `<details class="ms-section" data-ms-section="roll-tables" open><summary>${esc(t('Tables to roll'))}</summary>${rows ? `<ul class="ms-roll-tables">${rows}</ul>` : ''}${make}</details>`;
    }

    /* The page's neighbours in the web of relations (world/relations_graph.py
       neighbourhood), as Obsidian's local graph draws a note's: the page in
       the middle, each tie a line out to a name, the author's drawn ties in
       their own colour. Every name with a page opens it, from the drawing or
       from the list under it, which a keyboard reaches. */
    function relationsHtml(web) {
      const nodes = web?.nodes || [];
      if (!nodes.length) return '';
      const width = 440;
      const height = 300;
      const cx = width / 2;
      const cy = height / 2;
      const lines = name => {
        const out = [];
        for (const word of String(name || '').split(/\s+/)) {
          const last = out.length - 1;
          if (last >= 0 && (out[last] + ' ' + word).length <= 16) out[last] += ` ${word}`;
          else out.push(word);
        }
        return out.slice(0, 3);
      };
      const label = (name, x, y) => `<text x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="middle">${lines(name)
        .map((line, index) => `<tspan x="${x.toFixed(1)}" dy="${index ? '1.1em' : '0'}">${esc(line)}</tspan>`).join('')}</text>`;
      const at = new Map(nodes.map((node, index) => {
        const angle = -Math.PI / 2 + (2 * Math.PI * index) / nodes.length;
        return [node.id, { x: cx + 150 * Math.cos(angle), y: cy + 92 * Math.sin(angle) }];
      }));
      const ties = (web.edges || []).map(edge => {
        const point = at.get(edge.to);
        if (!point) return '';
        return `<line class="ms-web-tie is-${esc(edge.kind)}" x1="${cx}" y1="${cy}" x2="${point.x.toFixed(1)}" y2="${point.y.toFixed(1)}"><title>${esc(t(edge.label || ''))}</title></line>`;
      }).join('');
      const marks = nodes.map(node => {
        const point = at.get(node.id);
        const open = node.page ? ` data-gazetteer-id="${esc(node.page)}"` : '';
        return `<g class="ms-web-node is-${esc(node.group)}${node.page ? ' is-page' : ''}"${open}><circle cx="${point.x.toFixed(1)}" cy="${point.y.toFixed(1)}" r="6"></circle>${label(node.name, point.x, point.y + 18)}<title>${esc(node.name)}${node.kind_label ? ` · ${esc(t(node.kind_label))}` : ''}</title></g>`;
      }).join('');
      const centre = `<g class="ms-web-node is-centre"><circle cx="${cx}" cy="${cy}" r="9"></circle>${label(web.centre?.name, cx, cy + 22)}</g>`;
      const list = nodes.map(node => {
        const ties = (web.edges || []).filter(edge => edge.to === node.id).map(edge => t(edge.label || '')).filter(Boolean);
        const note = [...new Set(ties)].join(', ');
        return node.page ? chipHtml({ id: node.page, name: node.name }, note)
          : `<span class="ms-chip is-unwritten" title="${esc(t('No page yet'))}">${esc(node.name)}${note ? `<small>${esc(note)}</small>` : ''}</span>`;
      }).join('');
      const more = web.more ? `<p class="ms-note">${esc(t('{count} more ties are in the whole web of relations.', { count: web.more }))}</p>` : '';
      return `<details class="ms-section" data-ms-section="relations" open><summary>${esc(t('In the web of relations'))}</summary><svg class="ms-web" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(t('{name} and the names tied to it', { name: web.centre?.name || '' }))}">${ties}${centre}${marks}</svg><div class="ms-chips">${list}</div>${more}</details>`;
    }

    /* What the last rebuild changed among the places a page of the author's
       names (world/lore_scope.py _rebuild_changes): each said, with the
       page the place has now. */
    function rebuildChangesHtml(rows) {
      if (!rows?.length) return '';
      return `<details class="ms-section" data-ms-section="rebuild-changes" open><summary>${esc(t('Changed since the rebuild'))}</summary><ul class="ms-items">${rows.map(row =>
        `<li class="ms-item ms-item-change"><span>${esc(row.text || '')}</span>${row.id ? ` ${chipHtml({ id: row.id, name: row.name }, '')}` : ''}</li>`).join('')}</ul><p class="ms-note">${esc(t('Your words are as you wrote them; read them again against the world as it is now.'))}</p></details>`;
    }

    function lexiconHtml(lexicon) {
      if (!lexicon?.length) return '';
      return `<details class="ms-section" data-ms-section="lexicon"><summary>${esc(t('Lexicon'))} <small>${esc(t('{count} roots', { count: lexicon.length }))}</small></summary><p class="ms-lexicon">${lexicon.map(row => `<span><b>${esc(row.form)}</b> ${esc(row.meaning)}</span>`).join('')}</p><p class="ms-note" data-i18n="Roots seen in this tongue&#x27;s place names; join two for a new name.">Roots seen in this tongue's place names; join two for a new name.</p></details>`;
    }

    function figuresHtml(figures) {
      const rows = (figures || []).map(row => ({ ...row, src: figureSrc(row.path) })).filter(row => row.src);
      if (!rows.length) return '';
      return `<details class="ms-section" data-ms-section="figures" open><summary data-i18n="Figures">Figures</summary>${rows.map(row => `<figure class="ms-figure"><img src="${esc(row.src)}" alt="${esc(row.label)}" loading="lazy"><figcaption>${esc(row.label)}${(row.kind === 'arms' && !row.insert_path) || row.kind === 'picture' || row.kind === 'star chart' ? '' : ` <button type="button" class="btn btn-ghost btn-sm" data-insert-figure="${esc(row.insert_path || row.path)}" data-caption="${esc(row.label)}"${canInsertFigure ? '' : ' disabled'} data-i18n="Insert figure">Insert figure</button>`}</figcaption></figure>`).join('')}</details>`;
    }

    /* A tongue's pictures: its script, folded away until wanted, and the
       family of tongues it belongs to. Each downloads as SVG for a handout. */
    function tongueFiguresHtml(rows, ringId) {
      const items = (rows || []).map(row => ({ ...row, src: tongueFigureSrc(row.kind, row.tongue) }))
        .filter(row => row.src);
      // The script opens the tongue's studio (tongue-studio.js): its font,
      // its signs redrawn, its grammar and its family of words.
      const studio = row => {
        const world = /\/api\/worlds\/([^/]+)\/tongues\//.exec(row.src || '')?.[1];
        if (row.kind !== 'script' || !world) return '';
        return ` <button type="button" class="btn btn-ghost btn-sm" data-tongue-studio="${esc(row.tongue)}"${ringId ? ` data-tongue-studio-ring="${esc(ringId)}"` : ''} data-tongue-studio-world="${esc(decodeURIComponent(world))}" data-tongue-studio-label="${esc(row.label || '')}" data-i18n="Font, signs and grammar">Font, signs and grammar</button>`;
      };
      return items.map(row => `<details class="ms-section" data-ms-section="tongue-${esc(row.kind)}"${row.kind === 'tree' ? ' open' : ''}><summary>${esc(row.title)}</summary><figure class="ms-figure ms-tongue-figure"><img src="${esc(row.src)}" alt="${esc(row.title)}" loading="lazy"><figcaption>${esc(row.note || '')} <a class="btn btn-ghost btn-sm" href="${esc(row.src)}" download="${esc(row.file || 'tongue.svg')}" data-i18n="Download SVG">Download SVG</a>${studio(row)}</figcaption></figure></details>`).join('');
    }

    /* The "Say it in…" box on a tongue's page (sayInTongue answers it). */
    function sayHtml(dossier) {
      const tongue = (dossier.tongue_figures || [])[0]?.tongue;
      if (dossier.kind !== 'tongues' || !tongue) return '';
      return `<details class="ms-section" data-ms-section="say" open><summary>${esc(t('Say it in {tongue}', { tongue: dossier.name || '' }))}</summary>
        <div class="tongue-say" data-tongue-say="${esc(tongue)}">
          <label><span data-i18n="An English line">An English line</span><input type="text" maxlength="280" data-tongue-say-text placeholder="We swear by the old road" data-i18n-attrs="placeholder"></label>
          <button type="button" class="btn btn-ghost btn-sm" data-tongue-say-go="line" data-tip="Show how this English line is said and written in this tongue." data-i18n="Say it">Say it</button>
        </div>
        <div class="tongue-say-result" data-tongue-say-result aria-live="polite"></div></details>`;
    }

    /* A character's family (world/family.py) as a ladder of generations,
       each spouse beside the one they married. */
    function familyHtml(family) {
      const nodes = family?.nodes || [];
      if (nodes.length < 2) return '';
      const labels = {'-3': t('Great-grandparents'), '-2': t('Grandparents'), '-1': t('Parents'), '0': '',
        '1': t('Children'), '2': t('Grandchildren'), '3': t('Great-grandchildren')};
      const married = new Map();
      for (const edge of family.edges || []) {
        if (edge.kind !== 'spouse') continue;
        married.set(edge.from, [...(married.get(edge.from) || []), {id: edge.to, status: edge.status}]);
        married.set(edge.to, [...(married.get(edge.to) || []), {id: edge.from, status: edge.status}]);
      }
      const person = node => {
        const years = [node.born, node.died].filter(Boolean).join(' – ');
        // Their house's arms, once drawn (world/gazetteer.py _with_house_arms).
        const armsSrc = node.arms ? figureSrc(node.arms) : null;
        const arms = armsSrc ? `<img class="ms-family-arms" src="${esc(armsSrc)}" alt="${esc(t('Arms of {name}', { name: node.arms_house || node.house || '' }))}" loading="lazy">` : '';
        const text = `${arms}${esc(node.name)}${years ? `<small>${esc(years)}</small>` : ''}`;
        const root = node.id === family.root ? ' is-root' : '';
        return node.page
          ? `<button type="button" class="ms-chip ms-family-person${root}" data-gazetteer-id="characters:${esc(node.id)}">${text}</button>`
          : `<span class="ms-chip ms-family-person is-unwritten${root}" title="No page yet" data-i18n-attrs="title">${text}</span>`;
      };
      const rows = [...new Set(nodes.map(node => node.generation))].sort((a, b) => a - b).map(level => {
        const inRow = nodes.filter(node => node.generation === level);
        const placed = new Set();
        const parts = [];
        for (const node of inRow) {
          if (placed.has(node.id)) continue;
          placed.add(node.id);
          const group = [person(node)];
          for (const {id: spouse, status} of married.get(node.id) || []) {
            const other = inRow.find(item => item.id === spouse);
            if (other && !placed.has(other.id)) {
              placed.add(other.id);
              const label = globalThis.AtlasFamilyChart?.label(status) || status || t('married to');
              const mark = status && status !== 'married' ? esc(label) : '⚭';
              group.push(`<span class="ms-family-wed" title="${esc(label)}" aria-label="${esc(label)}">${mark}</span>`, person(other));
            }
          }
          parts.push(`<span class="ms-family-couple">${group.join('')}</span>`);
        }
        return `<div class="ms-family-row"><span class="ms-family-label">${esc(labels[String(level)] || '')}</span><div class="ms-family-people">${parts.join('')}</div></div>`;
      });
      return `<details class="ms-section" data-ms-section="family" open><summary data-i18n="Family tree">Family tree</summary><div class="ms-family">${rows.join('')}</div></details>`;
    }

    /* A character's natal sky (web/sky-dates.js): the sky at their birth
       from their page's Born date and home, as an engraved wheel. */
    function natalHtml(dossier) {
      if (dossier?.kind !== 'characters' || !dossier.id) return '';
      const id = String(dossier.id).replace(/^characters:/, '');
      return `<details class="ms-section" data-ms-section="natal-sky"><summary data-i18n="Natal sky">Natal sky</summary><p class="ms-note" data-i18n="The sky at their birth from the Born date and home on their page: the rising constellation, the suns, the moons and the planets, as an engraved wheel to keep.">The sky at their birth from the Born date and home on their page: the rising constellation, the suns, the moons and the planets, as an engraved wheel to keep.</p><button type="button" class="btn btn-ghost btn-sm" data-sky-dates="natal" data-sky-dates-character="${esc(id)}" data-sky-dates-name="${esc(dossier.name || '')}" data-i18n="Draw the natal sky">Draw the natal sky</button></details>`;
    }

    /* A tongue's given names for a character, each a page away. */
    function personNamesHtml(dossier) {
      const rows = dossier.person_names || [];
      if (!rows.length) return '';
      const tongue = dossier.tongue_label || dossier.name || '';
      const item = (row, pronouns = '') => `<li><b>${esc(row.name)}</b>${voiceHtml({ text: row.name, tongue: pageTongue(dossier) })} <small>${esc(row.say || '')}${row.meaning ? ` · “${esc(row.meaning)}”` : ''}</small>${canAddCharacter ? ` <button type="button" class="btn btn-ghost btn-sm" data-add-character="${esc(row.name)}" data-tip="Create a character page for this name in the Compendium." data-character-tongue="${esc(tongue)}"${pronouns ? ` data-character-pronouns="${esc(pronouns)}"` : ''} data-i18n="Add as character">Add as character</button>` : ''}</li>`;
      return `<details class="ms-section" data-ms-section="person-names" open><summary>${esc(t('Names for a character'))} <small>${esc(t('in {tongue}', { tongue }))}</small></summary><ul class="ms-person-names">${rows.map(row => item(row)).join('')}</ul>${namesByFormHtml(dossier.person_names_by_form, item)}<p class="ms-note">${esc(canAddCharacter ? t('Given names this tongue would give, from its own roots. Add one and it has a character page whose tongue is this one.') : t('Given names this tongue would give, from its own roots.'))}</p></details>`;
    }

    /* The tongue's given names by form (world/given_forms.py): each form's
       endings and a few names in it, or that it makes no distinction. */
    const NAME_FORMS = Object.freeze([['feminine', 'Feminine', 'she/her'], ['masculine', 'Masculine', 'he/him'],
      ['neutral', 'Neutral', 'they/them']]);
    function namesByFormHtml(byForm, item) {
      if (!byForm) return '';
      if (!byForm.marks) return `<p class="ms-note" data-person-forms="none">${esc(t('This tongue gives the same given names to everyone: it makes no distinction between feminine, masculine and neutral names.'))}</p>`;
      return `<div class="ms-person-forms" data-person-forms="marked">${NAME_FORMS.map(([form, label, pronouns]) => {
        const endings = (byForm.endings?.[form] || []).map(ending => `-${ending}`).join(', ');
        const names = byForm.names?.[form] || [];
        return `<div data-person-form="${form}"><h4>${esc(t(label))}${endings ? ` <small>${esc(t('ends in {endings}', { endings }))}</small>` : ''}</h4><ul class="ms-person-names">${names.map(row => item(row, pronouns)).join('')}</ul></div>`;
      }).join('')}</div>`;
    }

    /* A lore page's other files (a PDF, a letter, a recording), each to
       download from the world's own files. */
    function attachmentsHtml(rows) {
      const files = (rows || []).filter(row => row?.path && fileSrc(row.path));
      if (!files.length) return '';
      const size = bytes => (bytes >= 1048576 ? `${decimalText((bytes / 1048576).toFixed(1))} MB` : `${Math.max(1, Math.round((bytes || 0) / 1024))} KB`);
      return `<details class="ms-section" data-ms-section="attachments" open><summary>${esc(t('Attached files'))}</summary><ul class="ms-items">${files.map(row =>
        `<li><a href="${esc(fileSrc(row.path))}" download="${esc(row.name)}">${esc(row.name)}</a> <small>${esc(size(row.bytes))}</small></li>`).join('')}</ul></details>`;
    }

    function waterworksFlowChartHtml(flow) {
      if (!flow || !Array.isArray(flow.before_m3s) || !Array.isArray(flow.after_m3s) || flow.before_m3s.length < 2) return '';
      const before = flow.before_m3s.map(Number);
      const after = flow.after_m3s.map(Number);
      const n = Math.min(before.length, after.length);
      const peak = Math.max(1e-3, ...before.slice(0, n), ...after.slice(0, n));
      const w = 280, h = 84, padL = 8, padR = 8, padT = 8, padB = 18;
      const plotW = w - padL - padR, plotH = h - padT - padB;
      const pts = arr => arr.slice(0, n).map((val, idx) => {
        const x = padL + (idx / Math.max(1, n - 1)) * plotW;
        const y = padT + plotH - (Math.max(0, val) / peak) * plotH;
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      }).join(' ');
      const months = [t('Midwinter'), t('Spring'), t('Midsummer'), t('Autumn')];
      const labels = [0, 3, 6, 9].map((m, idx) => {
        const x = padL + (m / Math.max(1, n - 1)) * plotW;
        return `<text x="${x.toFixed(1)}" y="${h - 3}" text-anchor="${idx === 0 ? 'start' : idx === 3 ? 'end' : 'middle'}" class="ww-flow-axis">${esc(months[idx])}</text>`;
      }).join('');
      const peakText = peak >= 100 ? Math.round(peak).toLocaleString() : peak.toFixed(1);
      return `<div class="ww-flow-chart">
        <div class="ww-flow-head"><span>${esc(t('Monthly flow below dam (m³/s)'))}</span><span class="side-note">${esc(t('Peak {peak} m³/s', { peak: peakText }))}</span></div>
        <svg viewBox="0 0 ${w} ${h}" class="ww-flow-svg" role="img" aria-label="${esc(t('Monthly river flow before and after the dam'))}">
          <line x1="${padL}" y1="${padT + plotH}" x2="${w - padR}" y2="${padT + plotH}" class="ww-flow-grid"></line>
          <polyline points="${pts(before)}" class="ww-flow-before"></polyline>
          <polyline points="${pts(after)}" class="ww-flow-after"></polyline>
          ${labels}
        </svg>
        <div class="ww-flow-legend">
          <span class="ww-flow-key is-before">${esc(t('Before dam'))}</span>
          <span class="ww-flow-key is-after">${esc(t('After dam'))}</span>
        </div>
      </div>`;
    }

    function pagesHtml(pages) {
      if (!pages?.length) return '';
      return `<details class="ms-section" data-ms-section="pages"><summary data-i18n="Pages">Pages</summary><div class="ms-chips">${pages.map(row => `<button type="button" class="ms-chip" data-open-page="${esc(row.path)}">${esc(row.title)}<small>${esc(t(row.label || 'Page'))}</small></button>`).join('')}</div></details>`;
    }

    /* The dossier as HTML. Sections come in the server's order; the year and
       the sensory prompts sit after the name, where a writer reaches first. */
    function dossierHtml(dossier, { yearFirst = false } = {}) {
      if (!dossier) return '';
      dossier = sayAll(dossier);
      const statuses = dossier.statuses || {};
      const sections = dossier.sections || [];
      const openIds = openAll ? new Set(sections.map(row => row.id)) : new Set(['name', 'climate', sections[0]?.id]);
      /* The key to the marks, in the words every other surface uses. */
      // The sentence is the reader's; the badges go in where it names them.
      const key = esc(t('{measured} unless marked{modelled}, {suggested} or{canon}'))
        .replace('{measured}', esc(t(PROVENANCE.measured))).replace('{modelled}', badgeHtml('modelled', statuses))
        .replace('{suggested}', badgeHtml('suggestion', statuses)).replace('{canon}', badgeHtml('authored', statuses));
      // What a rebuild changed under a page of the author's comes first.
      const parts = [`<p class="ms-provenance-key">${key}</p>`, rebuildChangesHtml(dossier.rebuild_changes)];
      let placed = false;
      const place = () => {
        if (placed) return;
        placed = true;
        if (dossier.waterworks_flow) {
          parts.push(`<details class="ms-section" data-ms-section="waterworks-flow" open><summary>${esc(t('Monthly river flow'))}</summary>${waterworksFlowChartHtml(dossier.waterworks_flow)}</details>`);
        }
        parts.push(seasonsHtml(dossier.seasons));
        parts.push(sensesHtml(dossier.senses, dossier.authored_senses, statuses));
      };
      // With its first section in the infobox, the page opens on the year
      // and the senses, where it would have reached them after that section.
      if (yearFirst && sections[0]?.id !== 'name') place();
      for (const section of sections) {
        if (section.id === 'name') {
          parts.push(sectionHtml(section, statuses, true));
          place();
          continue;
        }
        if (section.id !== sections[0]?.id && !placed) place();
        parts.push(sectionHtml(section, statuses, openIds.has(section.id), pageTongue(dossier)));
      }
      place();
      parts.push(structuredHtml(dossier.structured));
      parts.push(rollTablesHtml(dossier));
      if (dossier.kind === 'characters' && worldId) {
        const id = String(dossier.id).replace(/^(?:ring:[^:]+:)?characters:/, '');
        parts.push(`<button class="btn btn-ghost" type="button" data-family-chart="${esc(id)}" data-world="${esc(worldId)}" data-ring="${esc(dossier.ring_id || '')}" title="${esc(t('Open family tree'))}">${esc(t('Open family tree'))}</button>`);
      }
      parts.push(familyHtml(dossier.family_tree));
      parts.push(natalHtml(dossier));
      parts.push(neighboursHtml(dossier.neighbours));
      parts.push(chipsSectionHtml('reach', t('Within reach'), dossier.landmarks, row => `${row.kind_label || ''} · ${row.distance_km} km ${row.bearing || ''}`, true));
      parts.push(chipsSectionHtml('children', t('Pages under this one'), dossier.children, row => row.kind_label || '', true));
      parts.push(chipsSectionHtml('connected', t('Connected'), dossier.related, row => row.relation || '', true));
      parts.push(relationsHtml(dossier.relation_graph));
      parts.push(lexiconHtml(dossier.lexicon));
      parts.push(personNamesHtml(dossier));
      parts.push(sayHtml(dossier));
      parts.push(tongueFiguresHtml(dossier.tongue_figures, dossier.ring_id));
      parts.push(figuresHtml(dossier.figures));
      parts.push(pagesHtml(dossier.pages));
      parts.push(attachmentsHtml(dossier.attachments));
      for (const text of dossier.caveats || []) parts.push(`<p class="ms-caveat">${esc(text)}</p>`);
      const html = parts.join('');
      return jumpHtml(html) + html;
    }

    /* A settlement's dossier runs to a dozen sections and ten screens; a
       row of its section titles under the key reaches any of them in one
       click. Short dossiers do without. Each title is the summary's own
       text, already escaped, up to its first badge. */
    function jumpHtml(html) {
      const rows = [...html.matchAll(/<details class="ms-section" data-ms-section="([^"]+)"[^>]*><summary[^>]*>([^<]*)/g)]
        .map(match => ({ id: match[1], title: match[2].trim() })).filter(row => row.title);
      if (rows.length < JUMP_FROM) return '';
      return `<nav class="ms-jump" aria-label="${esc(t('Sections of this entry'))}"><span class="ms-jump-label" aria-hidden="true">${esc(t('Contents'))}</span>${rows.map(row =>
        `<button type="button" class="ms-jump-link" data-ms-jump="${row.id}">${row.title}</button>`).join('')}</nav>`;
    }

    function quickStartHtml(gazetteer) {
      const entries = gazetteer?.entries || [];
      if (!entries.length) return '';
      const rows = entries.filter(row => row.kind === 'world'
        || (row.kind === 'cities' && /^Capital/.test(String(row.subtitle || '')))).slice(0, 8);
      if (!rows.length) return '';
      return `<p data-i18n="Start with">Start with</p><div class="ms-chips">${rows.map(row => chipHtml(row, row.kind === 'world' ? t('the planet') : t('capital'))).join('')}</div>`;
    }


    function resultsHtml(rows, { query = '', emptyText = '' } = {}) {
      if (!rows.length) {
        return `<li class="manuscript-link-empty">${esc(emptyText || (query ? t('Nothing in the world or the vault answers to “{query}”.', { query }) : t('Nothing to show.')))}</li>`;
      }
      return rows.map(row =>
        `<li><button type="button" class="manuscript-link-item" data-path="${esc(row.path || '')}" data-title="${esc(row.title)}"${row.gazetteerId ? ` data-gazetteer-id="${esc(row.gazetteerId)}"` : ''}${row.ringId ? ` data-ring-id="${esc(row.ringId)}"` : ''}>
          <span class="manuscript-link-title">${esc(row.title)}</span>
          <span class="manuscript-link-kind">${esc(t(row.label || ''))}</span>${row.ringName ? `<span class="gazetteer-ring-tag">${esc(row.ringName)}</span>` : ''}${row.subtitle ? `<span class="manuscript-link-sub">${esc(row.subtitle)}</span>` : ''}
        </button></li>`).join('');
    }

    function groupsHtml(active) {
      return GROUPS.map(([id, label]) =>
        `<button type="button" data-gazetteer-group="${esc(id)}" class="${id === active ? 'active' : ''}" aria-pressed="${id === active ? 'true' : 'false'}">${esc(t(label))}</button>`).join('');
    }

    function headerHtml(dossier, { arms: withArms = true, voice = true } = {}) {
      dossier = sayAll(dossier);
      const say = dossier.pronunciation || {};
      const bits = [];
      if (dossier.subtitle) bits.push(dossier.subtitle);
      if (say.say) bits.push(say.gloss ? t('said {say}, “{gloss}”', { say: say.say, gloss: say.gloss }) : t('said {say}', { say: say.say }));
      const speaker = voice ? nameVoiceHtml(dossier) : '';
      const kindHead = [dossier.kind_label || t('Entry'), dossier.ring_name || ''].filter(Boolean).join(' · ');
      const title = `<span class="manuscript-side-kind">${esc(kindHead)}</span><h3>${esc(dossier.name)}${speaker}</h3>${bits.length ? `<p class="manuscript-side-subtitle">${esc(bits.join(' · '))}</p>` : ''}`;
      /* A realm's arms stand beside its name, as a wiki's infobox shows a
         flag; the Figures section below keeps them to insert. */
      const arms = withArms ? (dossier.figures || []).find(row => row.kind === 'arms') : null;
      const src = arms ? figureSrc(arms.path) : null;
      if (!src) return title;
      return `<div class="ms-header-title"><div>${title}</div><img class="ms-header-arms" src="${esc(src)}" alt="${esc(arms.label)}"></div>`;
    }

    /* The facts a reader wants first, beside the text, as an encyclopedia's
       infobox: the arms, where on the world it lies, and the dossier's
       first section when that section is facts alone (the body then leaves
       it out, so nothing is said twice). */
    function infoboxHtml(dossier, { mapSrc = null } = {}) {
      dossier = sayAll(dossier);
      const statuses = dossier.statuses || {};
      const first = infoboxSection(dossier);
      const arms = (dossier.figures || []).find(row => row.kind === 'arms');
      const armsSrc = arms ? figureSrc(arms.path) : null;
      const place = dossier.location;
      const parts = [`<p class="gazetteer-infobox-title">${esc(dossier.name)}</p>`];
      if (armsSrc) {
        parts.push(`<figure class="gazetteer-infobox-arms"><img src="${esc(armsSrc)}" alt="${esc(arms.label)}" loading="lazy"><figcaption>${esc(arms.label)}</figcaption></figure>`);
      }
      /* The page's own picture, as an encyclopedia leads with one: a town's
         plan, a sheet of this place. Another place's picture (a realm's
         capital's plan) stays in Figures. */
      const lead = (dossier.figures || []).find(row => row.kind !== 'arms'
        && String(row.label || '').includes(String(dossier.name || '\u0000')));
      const leadSrc = lead ? figureSrc(lead.path) : null;
      if (leadSrc) {
        parts.push(`<figure class="gazetteer-infobox-image"><img src="${esc(leadSrc)}" alt="${esc(lead.label)}" loading="lazy"><figcaption>${esc(lead.label)}</figcaption></figure>`);
      }
      if (mapSrc && place && Number.isFinite(place.lat) && Number.isFinite(place.lon)) {
        const point = locatorPoint(place.lat, place.lon);
        parts.push(`<figure class="gazetteer-locator"><div class="gazetteer-locator-frame"><img src="${esc(mapSrc)}" alt="${esc(t('Where {name} lies on the world', { name: dossier.name }))}" loading="lazy"><div class="tile-picture" data-world-tiles aria-hidden="true"></div><span class="gazetteer-locator-dot" style="--x:${point.x}%;--y:${point.y}%" aria-hidden="true"></span></div><figcaption>${esc(coordinates(place.lat, place.lon))}</figcaption></figure>`);
      }
      if (first) {
        parts.push(`<p class="gazetteer-infobox-heading">${esc(first.title)}</p>${factsHtml(first.facts, statuses)}`);
      }
      return parts.length > 1
        ? `<aside class="gazetteer-infobox" aria-label="${esc(t('At a glance'))}">${parts.join('')}</aside>` : '';
    }

    /* Where a reader came from and the shelf this page sits on: the
       gazetteer, the group, then every entry of this kind. */
    function crumbsHtml(dossier, kindInfo) {
      const kind = kindInfo || {};
      const steps = [`<button type="button" class="gazetteer-crumb" data-gazetteer-action="home">${esc(t('Gazetteer'))}</button>`];
      if (kind.group && kind.group_label) {
        steps.push(`<button type="button" class="gazetteer-crumb" data-gazetteer-group="${esc(kind.group)}">${esc(t(kind.group_label))}</button>`);
      }
      if (kind.id) {
        // The page's own kind, as its header says it (a story pin the author
        // did not call magic is a Landmark, not a Place of power); the step
        // still opens every entry of the kind.
        const label = dossier.kind_label || t(kind.label || '');
        steps.push(`<button type="button" class="gazetteer-crumb" data-gazetteer-kind="${esc(kind.id)}">${esc(label)}</button>`);
      }
      // A page of the author's lore under others: the pages above it, top first.
      for (const row of dossier.ancestors || []) {
        steps.push(`<button type="button" class="gazetteer-crumb" data-gazetteer-open="${esc(row.id)}">${esc(row.name)}</button>`);
      }
      steps.push(`<span class="gazetteer-crumb-here" aria-current="page">${esc(dossier.name)}</span>`);
      return `<nav class="gazetteer-crumbs" aria-label="${esc(t('Where this page sits'))}">${steps.join('<span class="gazetteer-crumb-sep" aria-hidden="true">›</span>')}</nav>`;
    }

    /* The entries on either side of this one, in the A–Z order of its kind. */
    function pagerHtml(around, kindLabel) {
      if (!around || (!around.previous && !around.next)) return '';
      const side = (row, rel, word) => row
        ? `<button type="button" class="gazetteer-pager-link is-${rel}" data-gazetteer-open="${esc(row.id)}"><small>${esc(word)}</small><span>${esc(row.name)}</span></button>`
        : '<span></span>';
      return `<nav class="gazetteer-pager" aria-label="${esc(t('More of this kind: {kind}', { kind: kindLabel || '' }))}">${side(around.previous, 'previous', t('Previous'))}${side(around.next, 'next', t('Next'))}</nav>`;
    }

    /* Every kind of entry the world holds, by group, with how many. */
    function kindsHtml(kinds) {
      const groups = new Map();
      for (const kind of kinds || []) {
        if (!kind?.count || kind.id === 'world') continue;
        const key = kind.group_label || '';
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(kind);
      }
      if (!groups.size) return '';
      return `<section class="gazetteer-kinds"><h4>${esc(t('Browse by kind'))}</h4>${[...groups].map(([label, rows]) =>
        `<div class="gazetteer-kinds-group"><p>${esc(t(label))}</p><div class="gazetteer-kinds-list">${rows.map(kind =>
          `<button type="button" class="gazetteer-kind" data-gazetteer-kind="${esc(kind.id)}">${esc(t(kind.label))}<small>${esc(String(kind.count))}</small></button>`).join('')}</div></div>`).join('')}</section>`;
    }

    /* One kind's entries A to Z, under their letters, with a row of the
       letters to jump by. */
    function alphabetHtml(kindInfo, entries) {
      const letters = alphabetical(entries);
      const label = t(kindInfo?.label || '');
      const bar = letters.map(([letter]) =>
        `<button type="button" class="gazetteer-letter" data-gazetteer-letter="${esc(letter)}">${esc(letter)}</button>`).join('');
      const body = letters.map(([letter, rows]) => `<details class="gazetteer-az-letter" data-letter="${esc(letter)}" open><summary><span>${esc(letter)}</span><small>${esc(String(rows.length))}</small></summary><ul>${rows.map(row => {
        const sub = [row.ring_name, row.subtitle ? subtitleOf(row) : ''].filter(Boolean).join(' · ');
        return `<li><button type="button" class="gazetteer-az-entry" data-gazetteer-id="${esc(row.id)}">${esc(row.name)}${sub ? `<small>${esc(sub)}</small>` : ''}</button></li>`;
      }).join('')}</ul></details>`).join('');
      return `<section class="gazetteer-az" data-gazetteer-az aria-label="${esc(t('{kind}, A to Z', { kind: label }))}">
        <header class="gazetteer-az-head"><h4>${esc(t('{kind}, A to Z', { kind: label }))} <small>${esc(String(entries.length))}</small></h4>
          <div class="gazetteer-az-actions">
            <input type="search" class="gazetteer-az-filter" data-gazetteer-az-filter placeholder="Type to filter…" aria-label="Filter this list" autocomplete="off" data-i18n-attrs="placeholder aria-label">
            <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-az-fold="open">${esc(t('Expand all groups'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-az-fold="close">${esc(t('Collapse all groups'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="print-list">${esc(t('Print this list'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="print-kind"${entries.length > PRINT_KIND_LIMIT ? ` disabled title="${esc(t('Print every page of a kind with at most {count} entries', { count: PRINT_KIND_LIMIT }))}"` : ''}>${esc(t('Print every page'))}</button>
            <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="home">${esc(t('All kinds'))}</button>
          </div></header>
        <nav class="gazetteer-az-letters" aria-label="${esc(t('Jump to a letter'))}">${bar}</nav>
        <p class="gazetteer-az-status" role="status" data-gazetteer-az-status hidden></p>${body}</section>`;
    }

    /* The pages read lately in this world, newest first. */
    function historyHtml(rows) {
      if (!rows?.length) return '';
      return `<section class="gazetteer-history"><h4>${esc(t('Recently read'))}</h4><div class="ms-chips">${rows.map(row =>
        chipHtml(row, row.kind_label ? t(row.kind_label) : '')).join('')}</div></section>`;
    }

    return { dossierHtml, quickStartHtml, resultsHtml, groupsHtml, headerHtml, badgeHtml,
             infoboxHtml, crumbsHtml, pagerHtml, kindsHtml, alphabetHtml, historyHtml, nameVoiceHtml };
  }

  /* A–Z pages above this many entries are a list, not a book: the print
     of every page of a kind stops here. */
  const PRINT_KIND_LIMIT = 80;
  /* How long a print waits for its pictures. */
  const PRINT_WAIT_MS = 4000;

  /* The first section, when it is facts alone, moves into the infobox. */
  function infoboxSection(dossier) {
    const first = (dossier?.sections || [])[0];
    if (!first?.facts?.length || first.paragraphs?.length || first.items?.length) return null;
    return first;
  }

  /* The name a list sorts by: no leading article, no accents, no case. */
  function sortKey(name) {
    return String(name || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/^(the|a|an)\s+/i, '').replace(/^[^A-Za-z0-9]+/, '').toLowerCase();
  }

  /* Entries in letters: [[letter, rows]], A to Z, '#' for the rest. */
  function alphabetical(entries) {
    const sorted = [...(entries || [])].sort((a, b) =>
      sortKey(a.name).localeCompare(sortKey(b.name)) || String(a.name).localeCompare(String(b.name)));
    const letters = new Map();
    for (const row of sorted) {
      const first = sortKey(row.name).charAt(0).toUpperCase();
      const letter = /^[A-Z]$/.test(first) ? first : '#';
      if (!letters.has(letter)) letters.set(letter, []);
      letters.get(letter).push(row);
    }
    return [...letters];
  }

  /* The entries of one kind either side of `id`, in A–Z order. */
  function neighboursInKind(index, id) {
    const entry = (index?.entries || []).find(row => row.id === id);
    if (!entry) return null;
    const rows = alphabetical((index.entries || []).filter(row => row.kind === entry.kind))
      .flatMap(([, list]) => list);
    const at = rows.findIndex(row => row.id === id);
    if (rows.length < 2 || at < 0) return null;
    return { kind: entry.kind, previous: rows[at - 1] || null, next: rows[at + 1] || null };
  }

  /* Latitude and longitude as a point on a whole-world equirectangular
     sheet, in percent from its left and top edges. */
  function locatorPoint(lat, lon) {
    const x = ((Number(lon) + 180) % 360 + 360) % 360 / 3.6;
    const y = (90 - Math.max(-90, Math.min(90, Number(lat)))) / 1.8;
    return { x: Math.round(x * 100) / 100, y: Math.round(y * 100) / 100 };
  }

  function homeMapPoint(lon, lat, projection = HOME_PROJECTION) {
    // Realm rings are cut at both frame edges. Keep their +180 degree
    // endpoints on the right meridian when the point projection wraps.
    const point = Projection.toFraction(projection, Math.min(lon, 180 - 1e-8), lat);
    return { x: point.x * 100, y: point.y * 100 };
  }

  function homeRingPath(ring, projection = HOME_PROJECTION) {
    if (ring.length < 3) return '';
    const points = [];
    for (let i = 0; i < ring.length; i++) {
      const [lon, lat] = ring[i];
      const [nextLon, nextLat] = ring[(i + 1) % ring.length];
      // Long straight frame edges become curved meridians on this map.
      const steps = Math.max(1, Math.ceil(Math.abs(nextLat - lat) / 3));
      for (let j = 0; j < steps; j++) {
        const point = homeMapPoint(lon + (nextLon - lon) * j / steps, lat + (nextLat - lat) * j / steps, projection);
        points.push(`${point.x.toFixed(3)},${point.y.toFixed(3)}`);
      }
    }
    return `M${points.join('L')}Z`;
  }

  function coordinates(lat, lon) {
    const ns = `${decimalText(Math.abs(lat).toFixed(1))}°${lat >= 0 ? 'N' : 'S'}`;
    const ew = `${decimalText(Math.abs(lon).toFixed(1))}°${lon >= 0 ? 'E' : 'W'}`;
    return `${ns} ${ew}`;
  }

  /* The world's relief, without its caption, flat: what a locator and the
     Compendium's home map are drawn on. */
  function worldMapUrl(worldId, projection = 'equirectangular') {
    if (!worldId) return null;
    return `/api/worlds/${encodeURIComponent(worldId)}/file/01_relief.png?projection=${encodeURIComponent(projection)}&caption=0`;
  }

  /* Where a scroll box should scroll so `target` can be read, or null when
     it already can. A target whose top sits in the upper third of the box
     is left alone, so a dossier opening right under the search does not
     jolt the page; anything above the box or lower in it (under a long list
     of results, or where the last dossier's related chips were) comes up to
     just under the top edge. All positions are client pixels. */
  function revealScrollTop({ scrollTop = 0, boxTop = 0, boxHeight = 0, targetTop = 0,
                             margin = 12, comfort = 1 / 3 } = {}) {
    const offset = targetTop - boxTop;
    if (offset >= 0 && offset <= boxHeight * comfort) return null;
    return Math.max(0, Math.round(scrollTop + offset - margin));
  }

  /* The element that actually scrolls `node`: the nearest ancestor whose
     overflow scrolls and which has something to scroll. The Compendium scrolls
     its own column on a wide window and the whole stacked layout on a
     narrow one; the window itself is never it. */
  function scrollParent(node, view) {
    const stop = node?.ownerDocument?.body;
    for (let el = node?.parentElement; el && el !== stop; el = el.parentElement) {
      const overflow = view?.getComputedStyle ? view.getComputedStyle(el).overflowY : '';
      if (/auto|scroll|overlay/.test(overflow) && el.scrollHeight > el.clientHeight + 1) return el;
    }
    return null;
  }

  /* The top of `box` that its own sticky children cover (a panel's title
     bar), so a revealed heading lands below them rather than under them. */
  function stickyInset(box, view, stickyHeader) {
    const top = box.getBoundingClientRect().top;
    let inset = 0;
    for (const child of box.children || []) {
      if (view.getComputedStyle(child).position !== 'sticky') continue;
      const rect = child.getBoundingClientRect();
      // A named header belongs at the top of this scrollport even while
      // its sticky position is being calculated during a fresh reveal.
      if (child === stickyHeader) inset = Math.max(inset, rect.height, rect.bottom - top);
      else if (rect.top - top < 1) inset = Math.max(inset, rect.bottom - top);
    }
    return inset;
  }

  /* Bring what the author just asked for into sight and, when asked, hand
     it the keyboard focus. Both places that show dossiers (the Compendium view
     and the Manuscript's world panel) redraw on every open, which drops the
     clicked button's focus while their box keeps its old scroll offset;
     after a click low in a long list, or on a chip at the foot of the last
     dossier, the new one is out of view. Only the box that holds the node
     scrolls, never the window, and it jumps rather than glides when the
     author asked for less motion. */
  function revealNode(node, { focus = false, win = null, stickyHeader = null } = {}) {
    const view = win || node?.ownerDocument?.defaultView || null;
    if (!node || !view) return;
    const box = scrollParent(node, view);
    if (box) {
      const bring = () => {
        const boxRect = box.getBoundingClientRect();
        const inset = stickyInset(box, view, stickyHeader);
        const top = revealScrollTop({
          scrollTop: box.scrollTop, boxTop: boxRect.top + inset, boxHeight: box.clientHeight - inset,
          targetTop: node.getBoundingClientRect().top,
        });
        if (top === null) return;
        const reduced = node.ownerDocument?.documentElement?.getAttribute?.('data-motion') === 'reduced'
          || Boolean(view.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
        if (typeof box.scrollTo === 'function') box.scrollTo({ top, behavior: reduced ? 'auto' : 'smooth' });
        else box.scrollTop = top;
      };
      bring();
      // What sits above the node can still be redrawing as it arrives (the
      // Write panel's character facts open for the page just chosen), which
      // slid the title back under the panel's bar. For a moment the node is
      // followed when its place in the box moves; the author's own
      // scrolling never moves it, so that is left alone.
      if (typeof view.ResizeObserver === 'function') {
        const place = () => node.getBoundingClientRect().top - box.getBoundingClientRect().top
          + box.scrollTop - stickyInset(box, view, stickyHeader);
        let last = place();
        const watch = new view.ResizeObserver(() => {
          if (!node.isConnected) { watch.disconnect(); return; }
          const now = place();
          if (Math.abs(now - last) < 1) return;
          last = now;
          bring();
        });
        for (const child of box.children || []) watch.observe(child);
        view.setTimeout?.(() => watch.disconnect(), 1000);
      }
    }
    if (focus && typeof node.focus === 'function') {
      if (!node.hasAttribute?.('tabindex')) node.setAttribute?.('tabindex', '-1');
      node.focus({ preventScroll: true });
    }
  }

  /* A click on a dossier's section list: open that section and bring it up.
     Answers whether the click was one. */
  function jumpToSection(event, root) {
    const button = event?.target?.closest?.('[data-ms-jump]');
    if (!button || (root && !root.contains?.(button))) return false;
    const scope = button.closest?.('.ms-jump')?.parentElement || root;
    const section = [...(scope?.querySelectorAll?.('details[data-ms-section]') || [])]
      .find(node => node.dataset.msSection === button.dataset.msJump);
    if (!section) return false;
    section.open = true;
    revealNode(section.querySelector?.('summary') || section, { focus: true });
    return true;
  }

  /* The Compendium tab's Gazetteer view: a search over every named thing, and one
     dossier at a time, rendered into the Compendium content area. */
  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const switchTab = context.switchTab || (() => {});
    const selectView = context.selectView || (() => {});
    const focusMap = context.focusMap || null;
    const showSpecies = context.showSpecies || null;
    const wakeVolcano = context.wakeVolcano || null;
    const copyText = context.copyText || null;
    const announce = context.announce || (() => {});
    const renderMarkdown = context.renderMarkdown || null;
    const openInManuscript = context.openInManuscript || null;
    // A realm's or a division's own regional child map (world/divisions.py).
    const openChildMap = context.openChildMap || null;
    // The editor for what a dossier shows (its `edit` record from the
    // server): a realm's prose, a town's description, an entry of the
    // author's lore, or new lore for the whole world.
    const editEntry = context.editEntry || null;
    /* A new page of the author's lore that applies to the open entry. */
    const writeLore = context.writeLore || null;
    /* The realm roster's doors, kept beside a realm's page: describe every
       realm, or add and remove nations on the World map. */
    const openDescribeAll = context.openDescribeAll || null;
    const openNations = context.openNations || null;
    const decorateRenames = context.decorateRenames || null;
    /* An event of the page's timeline, opened in the Chronicle. */
    const openChronicleEvent = context.openChronicleEvent || null;
    const ownedListeners = [];
    let initialized = false;
    let sequence = 0;
    let indexPromise = null;
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);

    const view = {
      worldId: null, index: null, indexWorld: null, query: '', group: '', sideQuery: '',
      // The region world whose hidden planet the Compendium shows, or null.
      planetWorld: null,
      entryId: null, dossier: null, dossierWorld: null, page: null, loading: false, error: '', kind: '', history: [],
      // The tag the A–Z of the author's lore is narrowed to, or ''.
      tag: '',
    };
    /* Pages read in this world, newest first; kept while the app is open. */
    const HISTORY_LENGTH = 10;
    /* Pages the author pinned in each world's Compendium, as Kanka's and
       Obsidian's bookmarks keep the pages a game master returns to. */
    const PINS_KEY = 'cartovox.compendiumPins.v1';
    const MAX_PINS = 24;

    function pinStore() {
      try {
        const value = JSON.parse((context.window || globalThis).localStorage?.getItem(PINS_KEY) || '{}');
        return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
      } catch (_) {
        return {};
      }
    }

    function pinsFor(worldId) {
      const rows = worldId ? pinStore()[worldId] : null;
      return Array.isArray(rows) ? rows.filter(row => typeof row?.id === 'string' && typeof row.name === 'string') : [];
    }

    function togglePin(dossier) {
      if (!view.worldId || !dossier?.id) return;
      const rows = pinsFor(view.worldId);
      const pinned = rows.some(row => row.id === dossier.id);
      const kept = pinned ? rows.filter(row => row.id !== dossier.id)
        : [...rows, { id: dossier.id, name: dossier.name || dossier.id, kind_label: dossier.kind_label || '' }].slice(-MAX_PINS);
      const store = pinStore();
      if (kept.length) store[view.worldId] = kept;
      else delete store[view.worldId];
      try {
        (context.window || globalThis).localStorage?.setItem(PINS_KEY, JSON.stringify(store));
      } catch (_) { /* A browser without storage keeps no pins. */ }
      render();
      announce('completed', pinned ? t('Page unpinned') : t('Page pinned'),
        pinned ? t('{name} is unpinned.', { name: dossier.name || '' })
          : t('{name} is pinned to the Compendium’s front page.', { name: dossier.name || '' }));
    }

    /* The tags the author's lore carries (world/lore_scope.py gazetteer_rows),
       A to Z, with how many pages carry each. */
    function sameTag(a, b) {
      return String(a || '').toLowerCase() === String(b || '').toLowerCase();
    }

    function loreTags(entries) {
      const counts = new Map();
      for (const row of entries || []) {
        if (row.kind !== 'lore') continue;
        for (const tag of row.tags || []) {
          const key = String(tag).toLowerCase();
          counts.set(key, [counts.get(key)?.[0] || tag, (counts.get(key)?.[1] || 0) + 1]);
        }
      }
      return [...counts.values()].map(([tag, count]) => ({ tag, count }))
        .sort((a, b) => a.tag.localeCompare(b.tag));
    }

    /* Every tag an index carries (world/author_tags.py), A to Z, with how
       many entries carry each. The author's lore keeps its own tags in its
       own files; they arrive here just the same through the index rows. */
    function entryTags(entries) {
      const counts = new Map();
      for (const row of entries || []) {
        for (const tag of row.tags || []) {
          const key = String(tag).toLowerCase();
          counts.set(key, [counts.get(key)?.[0] || tag, (counts.get(key)?.[1] || 0) + 1]);
        }
      }
      return [...counts.values()].map(([tag, count]) => ({ tag, count }))
        .sort((a, b) => a.tag.localeCompare(b.tag));
    }

    function tagFilterHtml(tags, attribute) {
      const chip = (tag, label, count) => `<button type="button" class="ms-chip lore-tag" ${attribute}="${escapeHtml(tag)}" aria-pressed="${sameTag(tag, view.tag) && (tag || !view.tag) ? 'true' : 'false'}">${escapeHtml(label)}${count ? `<small>${escapeHtml(String(count))}</small>` : ''}</button>`;
      const all = attribute === 'data-gazetteer-tag' ? chip('', t('All pages'), 0) : '';
      const heading = attribute === 'data-gazetteer-tag' ? t('Pages by tag') : t('Your lore by tag');
      return `<section class="gazetteer-history gazetteer-tags"><h4>${escapeHtml(heading)}</h4><div class="ms-chips" role="group" aria-label="${escapeHtml(t('Show the pages with a tag'))}">${all}${tags.map(row => chip(row.tag, `#${row.tag}`, row.count)).join('')}</div></section>`;
    }

    /* The tags on this page (world/author_tags.py): a dot in each tag's own
       colour, so the chip reads at a glance, and the way to change them. */
    function tagsStripHtml(dossier) {
      const rows = dossier.tags || [];
      const colour = value => /^#[0-9a-fA-F]{6}$/.test(String(value || '')) ? value : '#c8743a';
      return `<section class="author-tag-strip" data-gazetteer-tags aria-label="${escapeHtml(t('Tags on {name}', { name: dossier.name || '' }))}">
        <span class="side-label">${escapeHtml(t('Tags'))}</span>
        <div class="ms-chips">${rows.length ? rows.map(tag =>
          `<button type="button" class="ms-chip author-tag-chip" data-gazetteer-tag-open="${escapeHtml(tag.id)}"
            title="${escapeHtml(tag.explanation || '')}"><span class="author-tag-dot"
            style="background:${escapeHtml(colour(tag.colour))}" aria-hidden="true"></span>${escapeHtml(tag.name)}</button>`).join('')
          : `<span class="side-note">${escapeHtml(t('No tags yet.'))}</span>`}
          <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-tag-edit>${escapeHtml(t('Edit tags'))}</button>
        </div>
        <div class="gazetteer-tag-editor"></div>
      </section>`;
    }

    /* Open the tag picker for the page in view. The tag store and this
       module are loaded lazily; asking for them once redraws when they land. */
    function editTags(dossier) {
      if (!dossier?.id) return;
      const box = host()?.querySelector?.('.gazetteer-tag-editor');
      if (!box) return;
      const domain = context.authorTags?.();
      const picker = globalThis.AtlasAuthorTags?.picker;
      if (!domain || !picker) {
        context.ensureTags?.().then(() => { if (active() && view.dossier?.id === dossier.id) editTags(dossier); })
          .catch(() => {});
        return;
      }
      const tags = domain.current();
      const control = picker(doc, {
        tags,
        selected: (dossier.tags || []).map(row => row.name),
        onOpenTags: () => context.openTag?.(''),
        onChange: async names => {
          const ids = names.map(name => (tags.find(tag => String(tag.name).toLowerCase() === String(name).toLowerCase()) || {}).id)
            .filter(Boolean);
          try {
            await domain.assign(dossier.id, ids);
            if (active() && state.activeWorldId) open(dossier.id);
          } catch (error) {
            announce?.('failed', t('Tags not saved.'), error.message || '');
          }
        },
      });
      box.replaceChildren(control.element);
      control.element.querySelector('select')?.focus?.();
    }

    function pinsHtml(attribute = 'data-gazetteer-id=') {
      const rows = pinsFor(view.worldId);
      if (!rows.length) return '';
      return `<section class="gazetteer-history gazetteer-pins"><h4>${escapeHtml(t('Pinned pages'))}</h4><div class="ms-chips">${rows.map(row =>
        `<button type="button" class="ms-chip" ${attribute}"${escapeHtml(row.id)}">${escapeHtml(row.name)}${row.kind_label ? `<small>${escapeHtml(t(row.kind_label))}</small>` : ''}</button>`).join('')}</div></section>`;
    }
    /* A link's hover card: the entry it names, then its dossier's first
       facts once read (dossiers are kept per world for the next hover). */
    const preview = { timer: 0, node: null, card: null, id: '', dossiers: new Map(), cards: new Map(), cardsKey: '', cardsRead: null };
    const PREVIEW_DELAY_MS = 450;
    const PREVIEW_LINKS = '.ms-chip[data-gazetteer-id], [data-wikilink], [data-gazetteer-open], [data-compendium-open]';

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function host() {
      return elements.dossierContent || null;
    }

    function active() {
      return state.activeCodexView === 'gazetteer';
    }

    function reveal(node, options = {}) {
      revealNode(node, { ...options, win: context.window });
    }

    function dossierHeading() {
      return host()?.querySelector?.('.gazetteer-article header h3') || null;
    }

    // A later entry or note must not put a page back after the reader leaves it.
    function leaveEntry() {
      ++sequence;
      Object.assign(view, { entryId: null, dossier: null, page: null, loading: false, error: '' });
    }

    function forWorld() {
      const worldId = state.activeWorldId || null;
      if (view.worldId !== worldId) {
        leaveEntry();
        Object.assign(view, { worldId, index: null, indexWorld: null, query: '', group: '', sideQuery: '',
                              dossierWorld: null, kind: '', history: [] });
        preview.dossiers.clear();
      }
      return worldId;
    }

    async function json(url) {
      const response = await request(url);
      let body = null;
      try { body = await response.json(); } catch (error) { body = null; }
      return { ok: Boolean(response.ok), status: Number(response.status || 0), body };
    }

    /* The index is the world's as of one revision: a rebuild adds and
       renames places (a built island, a story pin), so a new revision reads
       the index again rather than searching the one from before it. */
    function currentRevision() {
      return String(state.activeWorldData?.active_revision || '');
    }

    function indexStale(worldId) {
      return !view.index || view.indexWorld !== worldId
        || view.indexRevision !== currentRevision();
    }

    async function loadIndex({ force = false } = {}) {
      const worldId = forWorld();
      if (!worldId || typeof request !== 'function') return null;
      const revision = currentRevision();
      if (!force && !indexStale(worldId)) return view.index;
      if (indexPromise && !force) return indexPromise;
      indexPromise = (async () => {
        let result;
        try {
          result = await json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer`);
        } catch (error) {
          result = { ok: false, status: 0, body: null };
        }
        if (!result.ok || state.activeWorldId !== worldId || !Array.isArray(result.body?.entries)) {
          return view.index;
        }
        view.index = result.body;
        view.indexWorld = worldId;
        view.indexRevision = revision;
        loadCards(worldId, revision);
        return view.index;
      })();
      try {
        return await indexPromise;
      } finally {
        indexPromise = null;
      }
    }

    /* Every realm's, town's, culture's and faith's pointer card, read once
       with the index (world/gazetteer.py build_gazetteer_cards): a card has
       its arms and facts at once rather than waiting for the dossier. */
    function loadCards(worldId, revision) {
      const key = `${worldId}\n${revision}`;
      if (preview.cardsKey === key) return preview.cardsRead;
      preview.cardsKey = key;
      preview.cards = new Map();
      // Dossiers read before a rebuild may name arms and figures it removed.
      preview.dossiers.clear();
      preview.cardsRead = json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/cards`).then(result => {
        if (!result.ok || preview.cardsKey !== key || !result.body?.cards) return;
        preview.cards = new Map(Object.entries(result.body.cards));
      }).catch(() => {});
      return preview.cardsRead;
    }

    /* The id a bare name answers to, from the loaded index; null until the
       index is in (callers may `prime()` it when a world opens). */
    function resolveName(title) {
      forWorld();
      return gazetteerIdFor(view.index, title, view.dossier?.ring_id || state.activeWorldData?.ring_system?.active_ring_id);
    }

    function prime() {
      const worldId = forWorld();
      if (worldId && indexStale(worldId)) loadIndex();
    }

    async function open(entryId) {
      const worldId = forWorld();
      if (!worldId || !entryId || typeof request !== 'function') return null;
      const turn = ++sequence;
      view.entryId = String(entryId);
      view.dossier = null;
      view.page = null;
      view.loading = true;
      view.error = '';
      render();
      reveal(host()?.querySelector?.('.gazetteer-status'));
      let result;
      try {
        result = await json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(entryId)}`);
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      if (turn !== sequence) return null;
      view.loading = false;
      if (!result.ok || !Array.isArray(result.body?.sections)) {
        view.error = result.body?.error || 'The dossier could not be read.';
        render();
        reveal(host()?.querySelector?.('.gazetteer-status'));
        return null;
      }
      view.dossier = result.body;
      view.dossierWorld = state.activeWorldData;
      preview.dossiers.set(String(entryId), result.body);
      remember(result.body);
      render();
      reveal(dossierHeading(), { focus: true });
      const page = (view.dossier.pages || []).find(row => /^codex\//.test(String(row.path || '')));
      if (page) await loadPage(page, turn);
      return view.dossier;
    }

    async function loadPage(page, turn = sequence, { show = false } = {}) {
      const worldId = view.worldId;
      view.page = { ...page, loading: true, markdown: '', failed: false };
      renderPage();
      let markdown = '';
      let failed = false;
      try {
        const response = await request(onBody(`/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(page.path)}`,
          page.ring_id || view.dossier?.ring_id));
        if (!response.ok) failed = true;
        else markdown = await response.text();
      } catch (error) {
        failed = true;
      }
      if (turn !== sequence) return;
      view.page = { ...page, loading: false, markdown, failed };
      renderPage();
      // A vault page the author opened from the dossier lands below it.
      if (show) reveal(doc.getElementById?.('gazetteer-page')?.firstElementChild, { focus: true });
    }

    function show(entryId) {
      switchTab('dossier');
      selectView('gazetteer');
      return open(entryId);
    }

    async function showName(title) {
      // A link can name a realm before the index has arrived; read it first
      // so the name opens its own page rather than a search for it.
      if (indexStale(forWorld())) await loadIndex();
      const id = resolveName(title);
      if (id) return show(id);
      switchTab('dossier');
      selectView('gazetteer');
      leaveEntry();
      view.query = String(title || '');
      render();
      return loadIndex().then(() => { redrawInPlace(); return null; });
    }

    function back() {
      const left = view.entryId;
      leaveEntry();
      render();
      // Back where the author was: on the entry they left when the index
      // still lists it, otherwise in the search box.
      const rows = [...(doc.getElementById?.('gazetteer-results')?.querySelectorAll?.('[data-gazetteer-id]') || [])];
      const row = rows.find(button => button.dataset.gazetteerId === left);
      reveal(row || doc.getElementById?.('gazetteer-search'), { focus: true });
    }

    async function copyBrief() {
      const dossier = view.dossier;
      if (!dossier?.brief_markdown) return false;
      try {
        if (typeof copyText !== 'function') throw new Error(t('No clipboard'));
        await copyText(dossier.brief_markdown);
        announce('completed', t('Brief copied'), t('{name} is on the clipboard as Markdown.', { name: dossier.name }));
        return true;
      } catch (error) {
        announce('failed', t('Brief not copied'), error.message || t('The clipboard is not available.'));
        return false;
      }
    }

    function resultsRows() {
      const query = view.query.trim();
      return searchWorld(view.index, [], query, view.group === 'pages' ? '' : view.group, query ? 20 : 40);
    }

    function paint(dossier = view.dossier) {
      const ringId = dossier?.ring_id;
      return renderers({
        escapeHtml, worldId: view.worldId, figureSrc: path => onBody(figureUrl(view.worldId, path), ringId), canInsertFigure: false, openAll: true,
        fileSrc: path => onBody(loreFileUrl(view.worldId, path), ringId),
        tongueFigureSrc: (kind, tongue) => onBody(tongueFigureUrl(view.worldId, kind, tongue), ringId),
        canAddCharacter: typeof request === 'function', canRoll: true,
      });
    }

    function renderResults() {
      const target = doc.getElementById?.('gazetteer-results');
      if (!target) return;
      const draw = paint();
      if (!view.index) {
        target.innerHTML = '<li class="manuscript-link-empty" data-i18n="Reading the world…">Reading the world…</li>';
        return;
      }
      // With a dossier open the index only returns when the author types.
      const query = view.query.trim();
      target.innerHTML = (view.dossier || view.loading || view.kind) && !query && !view.group
        ? '' : draw.resultsHtml(resultsRows(), { query });
      const groups = doc.getElementById?.('gazetteer-groups');
      if (groups) groups.innerHTML = draw.groupsHtml(view.group);
    }

    function renderPage() {
      const target = doc.getElementById?.('gazetteer-page');
      if (!target) return;
      const page = view.page;
      if (!page) { target.innerHTML = ''; return; }
      if (page.loading) { target.innerHTML = '<p class="ms-note" data-i18n="Loading the vault page…">Loading the vault page…</p>'; return; }
      if (page.failed) { target.innerHTML = '<p class="ms-note" data-i18n="The vault page could not be read.">The vault page could not be read.</p>'; return; }
      target.innerHTML = `<h4 class="gazetteer-page-title">${escapeHtml(page.title || t('From the vault'))}</h4><div class="manuscript-side-body dossier-content" id="gazetteer-page-body"></div>`;
      const body = doc.getElementById?.('gazetteer-page-body');
      if (!body) return;
      if (typeof renderMarkdown === 'function') {
        try { renderMarkdown(body, page.markdown); return; } catch (error) { /* plain text below */ }
      }
      body.textContent = page.markdown;
    }

    /* A settlement's dossier carries the same place-action row as its lore
       card and the cell inspector (place-actions.js), Plan this settlement
       included. Writing is this dossier's own Edit, so the row leaves its
       Write lore out rather than offer two doors to the same words. Without
       the module (Node tests) the plan link stands alone, as it did. */
    /* Lore may apply to a realm, people, faith, region or place
       (AtlasLoreCatalog.SCOPE_KINDS mirrors world/lore_scope.py). */
    function loreTarget(dossier) {
      const kinds = globalThis.AtlasLoreCatalog?.SCOPE_KINDS;
      return typeof writeLore === 'function' && Boolean(kinds?.has?.(String(dossier?.kind || '')))
        && Boolean(dossier?.id);
    }

    /* A page's own actions: the two a writer reaches for (Write with it,
       Show on map) as buttons, and the rest in one More menu, a menu button
       the keyboard opens with Enter, Space or the down arrow and walks with
       the arrows (moreKeys). Each item keeps its data-gazetteer-action, so
       onClick handles it wherever it sits. */
    function sheetEntryId(id) {
      return String(id || '').replace(/^ring:[^:]+:/, '');
    }

    // Looking at a cross-ring dossier is read-only. Select its sheet when an
    // author actually opens a tool that works with the active ring's files.
    async function editOnSheet(dossier, action) {
      const worldId = view.worldId;
      if (dossier.ring_id && !await globalThis.AtlasFlatWorldMap?.instance?.switchRing(dossier.ring_id, { worldId, restoreTab: false })) {
        announce('error', t('Could not switch to that ring.'));
        return;
      }
      if (state.activeWorldId === worldId) action(worldId, sheetEntryId(dossier.id));
    }

    function pageActionsHtml(dossier) {
      // Out of the Tab order: the arrows walk the menu (moreKeys).
      const item = 'role="menuitem" tabindex="-1" class="gazetteer-more-item"';
      const RULE = '<hr class="gazetteer-more-rule" role="separator">';
      const more = [
        !hasPageEditor(dossier) && dossier.edit && typeof editEntry === 'function' ? `<button type="button" ${item} data-gazetteer-action="edit" title="${escapeHtml(dossier.edit.lore_new ? t('Write lore that applies to the whole world') : dossier.edit.lore ? t('Change this entry’s category or what it applies to') : t('Change what the world wrote here, or write what it left blank; kept through regeneration'))}">${escapeHtml(dossier.edit.lore_new ? t('Write world lore') : t('Edit'))}</button>` : '',
        loreTarget(dossier) ? `<button type="button" ${item} data-gazetteer-action="write-lore" title="Start a page in Your lore that applies to this entry" data-i18n="Write lore about it" data-i18n-attrs="title">Write lore about it</button>` : '',
        /^realms:/.test(dossier.id || '') && typeof openDescribeAll === 'function' ? `<button type="button" ${item} data-gazetteer-action="describe-realms" title="${escapeHtml(t('Open Names and descriptions at the realms, with every field of each realm in one place'))}">${escapeHtml(t('Describe every realm'))}</button>` : '',
        /^realms:/.test(dossier.id || '') && typeof openNations === 'function' ? `<button type="button" ${item} data-gazetteer-action="nations" title="${escapeHtml(t('Opens Nations on the World map. Add a nation or remove one, then apply the rebuild it waits for.'))}">${escapeHtml(t('Add or remove nations'))}</button>` : '',
        view.worldId ? `<button type="button" ${item} data-gazetteer-action="pin" title="${escapeHtml(t('Pinned pages are listed on the Compendium’s front page'))}">${escapeHtml(pinsFor(view.worldId).some(row => row.id === dossier.id) ? t('Unpin this page') : t('Pin this page'))}</button>` : '',
        `<button type="button" ${item} data-gazetteer-action="copy" title="Copy the summary as Markdown" data-i18n="Copy summary" data-i18n-attrs="title">Copy summary</button>`,
        `<button type="button" ${item} data-gazetteer-action="print" title="${escapeHtml(t('Print this page, or save it as a PDF from the print dialog'))}">${escapeHtml(t('Print or PDF'))}</button>`,
        RULE,
        /^continents:L\d+$/.test(view.entryId || '') ? `<button type="button" ${item} data-open-continent-map="${escapeHtml(view.entryId.slice(12))}" title="This continent as its own detailed map (Tools › Continents)" data-i18n="Open continent map" data-i18n-attrs="title">Open continent map</button>` : '',
        dossier.child_map && typeof openChildMap === 'function' ? `<button type="button" ${item} data-gazetteer-action="child-map" title="${escapeHtml(t('A working map framed on {name}, its borders drawn in', { name: dossier.child_map.name }))}">${escapeHtml(t('Open a working map of {name}', { name: dossier.child_map.name }))}</button>` : '',
        view.worldId && dossier.location && dossier.site_map ? `<a ${item} href="/scene-studio.html?${escapeHtml(new URLSearchParams({world_id: view.worldId, article_id: dossier.id, site: dossier.site_map, name: dossier.name}).toString())}">${escapeHtml(t('Generate site map'))}</a>` : '',
        // A port's ship, a ruin's keep, a temple's catacombs: levels of scenes
        // seeded from this place (Scene Studio, web/site-builder.js).
        view.worldId && dossier.location && (dossier.site_map || /^cities:/.test(dossier.id || '')) ? `<a ${item} href="/scene-studio.html?${escapeHtml(new URLSearchParams({generate: 'site', world_id: view.worldId, article_id: dossier.id, name: dossier.name}).toString())}" title="${escapeHtml(t('Levels of battle maps seeded from this place: a ship in a port, a keep, tower, catacomb or temple at a site'))}">${escapeHtml(t('Generate a ship or dungeon'))}</a>` : '',
        view.worldId ? `<a ${item} href="/scene-studio.html?world_id=${encodeURIComponent(view.worldId)}&amp;article_id=${encodeURIComponent(dossier.id)}" title="Scene maps whose link names this article" data-i18n="Linked scene maps" data-i18n-attrs="title">Linked scene maps</a>` : '',
        RULE,
        dossier.location && (!dossier.region_map || dossier.disc_climate) && view.worldId && globalThis.AtlasPlaceClimate ? `<button type="button" ${item} data-gazetteer-action="climate-chart" title="${escapeHtml(t('This place’s months: temperature, rain, the dry season and its climate class'))}">${escapeHtml(t('Climate chart'))}</button>
          <button type="button" ${item} data-gazetteer-action="almanac" title="${escapeHtml(t('This place’s year of sunrise and sunset, moons, eclipses and tides'))}">${escapeHtml(t('Almanac'))}</button>` : '',
        /^volcanoes:/.test(dossier.id || '') && dossier.location && view.worldId && typeof wakeVolcano === 'function' ? `<button type="button" ${item} data-gazetteer-action="wake-volcano" title="${escapeHtml(t('Erupt {name} in the Cataclysm Lab and watch where its ash and lava go.', { name: dossier.name || '' }))}">${escapeHtml(t('Wake this volcano'))}</button>` : '',
        /^(biomes|species):/.test(dossier.id || '') && view.worldId && globalThis.AtlasFoodWeb ? `<button type="button" ${item} data-gazetteer-action="food-web" title="${escapeHtml(t('Who eats whom here, and what would follow if a species vanished or arrived'))}">${escapeHtml(t('Food web'))}</button>` : '',
        /^realms:/.test(dossier.id || '') && view.worldId && globalThis.AtlasRealmDashboard ? `<button type="button" ${item} data-gazetteer-action="realm-dashboard" title="${escapeHtml(t('Its people, harvest and army, trade, and how its speech shifts from town to town'))}">${escapeHtml(t('Realm dashboard'))}</button>` : '',
        /^(realms|cities):/.test(dossier.id || '') && view.worldId ? `<button type="button" ${item} data-gazetteer-action="foodways" data-format="md" title="${escapeHtml(t('What it eats, burns, wears and builds with, read from the world'))}">${escapeHtml(t('Cuisine sheet (Markdown)'))}</button>
          <button type="button" ${item} data-gazetteer-action="foodways" data-format="pdf" title="${escapeHtml(t('What it eats, burns, wears and builds with, read from the world'))}">${escapeHtml(t('Cuisine sheet (PDF)'))}</button>` : '',
        ['characters', 'cities'].includes(dossier.kind) && view.worldId && globalThis.AtlasPropsStudio ? `<button type="button" ${item} data-gazetteer-action="props" title="${escapeHtml(dossier.kind === 'characters' ? t('A wanted poster or a warrant for this character, printed from the world') : t('A broadsheet, charter or GM screen for this town, printed from the world'))}">${escapeHtml(t('Make a prop'))}</button>` : '',
        ['characters', 'realms'].includes(dossier.kind) && view.worldId && globalThis.AtlasTokenComposer ? `<button type="button" ${item} data-gazetteer-action="token-composer" title="${escapeHtml(t('Compose a round token or wax-seal medallion for this page'))}">${escapeHtml(t('Token & medallion'))}</button>` : '',
        RULE,
        `<button type="button" ${item} data-gazetteer-action="back" data-i18n="Back to the index">Back to the index</button>`,
      ].filter(Boolean)
        // Rules part the page's own actions, its maps, its sheets and the way
        // back; a rule with nothing on one side of it is dropped.
        .filter((entry, index, all) => entry !== RULE
          || (index > 0 && all[index - 1] !== RULE && index < all.length - 1))
        .join('');
      return `<div class="manuscript-side-page-actions">
        ${hasPageEditor(dossier) ? `<button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="${escapeHtml(dossier.id)}">${escapeHtml(t('Edit'))}</button>` : ''}
        ${typeof openInManuscript === 'function' ? '<button type="button" class="btn btn-primary btn-sm" data-gazetteer-action="manuscript" title="Open this dossier beside the chapter you are writing" data-i18n="Write with it" data-i18n-attrs="title">Write with it</button>' : ''}
        ${dossier.species_map && showSpecies
          ? `<button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="species-map">${escapeHtml(t('Show on map'))}</button>`
          : `<button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="map"${dossier.location && typeof focusMap === 'function' ? '' : ' disabled'} title="Show this place on the world map" data-i18n="Show on map" data-i18n-attrs="title">Show on map</button>`}
        <div class="gazetteer-more">
          <button type="button" class="btn btn-ghost btn-sm" id="gazetteer-more-button" data-gazetteer-more aria-haspopup="menu" aria-expanded="false" aria-controls="gazetteer-more-items" title="${escapeHtml(t('More actions'))}">${escapeHtml(t('More'))} <span aria-hidden="true">▾</span></button>
          <div class="gazetteer-more-items" id="gazetteer-more-items" role="menu" aria-labelledby="gazetteer-more-button" hidden>${more}</div>
        </div>
      </div>`;
    }

    /* The open realm's or town's cuisine sheet (world/foodways.py), as
       Markdown or a printed page, in the reader's language. */
    async function downloadFoodways(format) {
      const dossier = view.dossier;
      const language = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
      await trackWork(async () => {
        const response = await request(`/api/worlds/${encodeURIComponent(view.worldId)}/foodways/file?entry=${encodeURIComponent(dossier.id)}&format=${format}&lang=${encodeURIComponent(language)}`);
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          announce(body.error || t('The cuisine sheet could not be made.'));
          return;
        }
        Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(`${dossier.name || dossier.id} — ${t('Cuisine sheet')}`)}.${format}`, { document: doc });
        announce(t('Downloaded.'));
      }, { working: t('Writing…') });
    }

    function moreItems(menu) {
      return [...(menu?.querySelectorAll?.('[role="menuitem"]') || [])].filter(node => !node.disabled);
    }

    function closeMore({ focus = false } = {}) {
      const root = host();
      const menu = root?.querySelector?.('#gazetteer-more-items');
      const button = root?.querySelector?.('#gazetteer-more-button');
      if (menu && !menu.hidden) menu.hidden = true;
      button?.setAttribute?.('aria-expanded', 'false');
      doc.removeEventListener?.('pointerdown', onPointerOutside, true);
      if (focus) button?.focus?.({ preventScroll: true });
    }

    function openMore(first = true) {
      const root = host();
      const menu = root?.querySelector?.('#gazetteer-more-items');
      const button = root?.querySelector?.('#gazetteer-more-button');
      if (!menu || !button) return;
      menu.hidden = false;
      button.setAttribute('aria-expanded', 'true');
      doc.addEventListener?.('pointerdown', onPointerOutside, true);
      const items = moreItems(menu);
      (first ? items[0] : items[items.length - 1])?.focus?.({ preventScroll: true });
    }

    function onPointerOutside(event) {
      if (!event.target?.closest?.('.gazetteer-more')) closeMore();
    }

    /* The menu button pattern: arrows walk the items and wrap, Home and End
       jump, Escape closes back to the button, Tab closes and moves on. */
    function moreKeys(event) {
      const wrap = event.target?.closest?.('.gazetteer-more');
      if (!wrap) return false;
      const menu = wrap.querySelector('#gazetteer-more-items');
      const onButton = event.target.id === 'gazetteer-more-button';
      if (onButton) {
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          openMore(event.key === 'ArrowDown');
          return true;
        }
        if (event.key === 'Escape' && !menu.hidden) {
          event.preventDefault();
          closeMore({ focus: true });
          return true;
        }
        return false;
      }
      const items = moreItems(menu);
      const at = items.indexOf(event.target);
      if (at < 0) return false;
      const move = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 }[event.key];
      if (move !== undefined) {
        event.preventDefault();
        items[(move + items.length) % items.length].focus({ preventScroll: true });
        return true;
      }
      if (event.key === 'Escape') {
        event.preventDefault();
        closeMore({ focus: true });
        return true;
      }
      if (event.key === 'Tab') closeMore();
      return false;
    }

    function placeRowHtml(dossier, worldId) {
      const place = {
        id: dossier.id, name: dossier.name || '',
        lat: dossier.location?.lat, lon: dossier.location?.lon,
      };
      const actions = globalThis.AtlasPlaceActions;
      if (actions && dossier.region_map) {
        // A region world's own place: a scene kept at it, and its plan on
        // the region's fine ground.
        return actions.rowHtml({ ...place, id: String(dossier.id).replace(/^regionplaces:/, ''),
          gazetteerId: dossier.id }, { worldId, region: dossier.region_map,
          omit: ['write', 'inspect', 'journey-from', 'journey-to'] });
      }
      if (actions) return actions.rowHtml(place, { worldId, omit: ['write', 'edit'] });
      return `<div class="place-actions"><a class="btn btn-ghost btn-sm" href="/city-builder.html?${escapeHtml(new URLSearchParams({ world_id: worldId, place: String(dossier.id).replace(/^cities:/, '') }).toString())}" title="Open this place as a city at its true site, with its ground, rivers, roads, people and tongue; kept with the world" data-i18n="Open city" data-i18n-attrs="title">Open city</a></div>`;
    }

    function capitalActionHtml(dossier) {
      if (!context.makeCapital || !state.activeWorldId
          || !Number.isInteger(dossier.capital_candidate)) return '';
      return `<div class="place-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="make-capital">${escapeHtml(t('Make capital'))}</button>
        <span class="ms-note" role="status" data-gazetteer-capital-status></span>
      </div>`;
    }

    async function makeCapital(button) {
      const dossier = view.dossier;
      const status = host()?.querySelector('[data-gazetteer-capital-status]');
      button.disabled = true;
      try {
        const staged = await context.makeCapital(forWorld(), dossier.capital_candidate, dossier.id);
        if (status) status.textContent = staged ? t('Capital change staged. Apply it in Nations or Sculpt.')
          : t('That edit could not be prepared.');
      } finally {
        button.disabled = false;
      }
    }

    function cityAreaHtml(dossier) {
      const system = Units.current();
      const value = Units.convert('area-km2', dossier.target_area_km2, system);
      const people = dossier.area_population;
      let hint = '';
      if (people && value > 0) {
        const density = people / dossier.target_area_km2;
        hint = t('{count} people/{unit}', {count: (people / value).toLocaleString(doc.documentElement?.lang || 'en',
          {maximumSignificantDigits: 4}), unit: t(Units.areaSymbol(system))});
        if (density < 50 || density > 60000) hint += ' · ' + t('Unusual population density.');
      }
      return `<div class="place-actions">
        <label>${escapeHtml(t('Area ({unit})', {unit: t(Units.areaSymbol(system))}))}
          <input data-city-area data-system="${system}" type="number" step="any" min="0" placeholder="${escapeHtml(t('Optional'))}" value="${value == null ? '' : Number(value.toPrecision(12))}"></label>
        <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="city-area">${escapeHtml(t('Save area'))}</button>
        <span class="ms-note" role="status">${escapeHtml(hint)}</span></div>`;
    }

    const areaField = () => doc.querySelector?.('[data-city-area]');
    globalThis.CartoVoxClose?.watch('city-area', () => {
      const input = areaField();
      return input && input.value !== input.defaultValue && 'City area in Gazetteer';
    }, manual => {
      const button = areaField()?.parentElement.querySelector('[data-gazetteer-action="city-area"]');
      if (button?.disabled) return globalThis.CartoVoxClose.idle(() => button.isConnected && button.disabled);
      if (manual && button) return saveCityArea(button);
    });

    async function saveCityArea(button) {
      const {worldId, dossier} = view;
      const input = button.parentElement.querySelector('[data-city-area]');
      const status = button.parentElement.querySelector('[role="status"]');
      const area = Units.areaKm2(input.value, input.dataset.system);
      if (!input.reportValidity() || (area !== null && !(Number.isFinite(area) && area > 0))) {
        status.textContent = t('Enter an area greater than zero.');
        return;
      }
      button.disabled = true;
      try {
        const place = dossier.id.replace(/^(cities|regionplaces):/, '');
        const result = await Helpers.updateLoreOverrides({fetch: request, label: t('Area')}, worldId, edits => {
          edits.settlements ??= {};
          const fields = edits.settlements[place] ??= {};
          if (area === null) delete fields.target_area_km2;
          else fields.target_area_km2 = area;
          if (!Object.keys(fields).length) delete edits.settlements[place];
        });
        input.defaultValue = input.value;
        Helpers.adoptLoreOverrides(state, worldId, result);
        globalThis.AtlasTownPlans?.instance?.refresh();
        if (view.dossier === dossier) await open(dossier.id);
      } catch (error) {
        status.textContent = error.message;
        button.disabled = false;
      }
    }

    /* A settlement whose city read its ground before the map was rebuilt, or
       before the town moved, offers to read it again; never done on its own
       (world/city_world.py refresh_ground). */
    function cityGroundHtml(dossier) {
      const ground = dossier.city?.ground;
      const said = '<span class="ms-note" role="status" data-gazetteer-city-ground-status></span>';
      if (ground?.previous) return `<div class="place-actions gazetteer-city-ground" role="group" aria-label="${escapeHtml(t('City ground'))}">
        <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="city-ground-back">${escapeHtml(t('Put the old ground back'))}</button>
        <span class="ms-note">${escapeHtml(t('The ground was read again. Streets and buildings stay where they were, so a river may now cross them.'))}</span>
        ${said}</div>`;
      if (!ground?.stale) return '';
      return `<div class="place-actions gazetteer-city-ground" role="group" aria-label="${escapeHtml(t('City ground'))}">
        <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="city-ground" title="${escapeHtml(t('Read this city’s ground, rivers and coast from the map as it is now; its quarters and names stay'))}">${escapeHtml(t('Refresh ground from the map'))}</button>
        ${said}</div>`;
    }

    async function refreshCityGround(button, restore = false) {
      const worldId = forWorld();
      const city = view.dossier?.city;
      if (!worldId || !city) return;
      const line = host()?.querySelector?.('[data-gazetteer-city-ground-status]');
      button.disabled = true;
      if (line) line.textContent = t('Reading the ground at this place…');
      try {
        const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/city-ground`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ place_id: city.place_id, region: city.region_id || null, ...(restore ? { restore: true } : {}) }),
        });
        const body = await answer.json().catch(() => ({}));
        if (!answer.ok) throw new Error(body.error || t('The ground could not be read.'));
        open(view.entryId);
      } catch (error) {
        button.disabled = false;
        if (line) line.textContent = error.message;
      }
    }

    /* One roll on a table of this page, weighted as the table is
       (world/roll_tables.py draw), said under the table. */
    function rollTable(id) {
      const table = (view.dossier?.roll_tables || []).find(row => row.id === id);
      // A table's id is letters, numbers, - and _ (world/roll_tables.py IDENTITY).
      const line = /^[\w-]+$/.test(id) ? host()?.querySelector?.(`[data-roll-result="${id}"]`) : null;
      if (!table || !line) return;
      const total = table.entries.reduce((sum, row) => sum + row.weight, 0);
      const random = new Uint32Array(1);
      (globalThis.crypto || context.window?.crypto).getRandomValues(random);
      const rolled = Math.floor((random[0] / 2 ** 32) * total) + 1;
      let edge = 0;
      const row = table.entries.find(entry => { edge += entry.weight; return rolled <= edge; });
      line.textContent = t('Rolled {roll} of {total}: {text}', { roll: rolled, total, text: row?.text || '' });
    }

    /* A rumours table for this realm or biome, made from its ground and
       story (roll tables' generate), then the page again with it. */
    async function makeRumours(button) {
      const worldId = forWorld();
      const scope = view.dossier?.roll_table_scope;
      if (!worldId || !scope) return;
      const line = host()?.querySelector?.('[data-roll-table-status]');
      button.disabled = true;
      if (line) line.textContent = t('Making the table…');
      try {
        const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/roll-tables`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'generate', kind: 'rumours', scope: scope.id, revision: scope.revision }),
        });
        const body = await answer.json().catch(() => ({}));
        if (!answer.ok) throw new Error(body.error || t('The table could not be made.'));
        open(view.entryId);
      } catch (error) {
        button.disabled = false;
        if (line) line.textContent = error.message;
      }
    }

    /* The locator's and the home map's relief drawn from the World map's
       tiles (tile-picture.js) at the frame's size in device pixels, over
       their first picture. Each frame asks for its own projection, so its
       locator dot or realm stays on its ground. */
    function paintWorldTiles(root) {
      const pictures = globalThis.AtlasTilePicture;
      const worldId = view.worldId;
      if (!pictures || !worldId) return;
      for (const layer of root?.querySelectorAll?.('[data-world-tiles]') || []) {
        pictures.watch(layer, () => {
          const relief = layer.isConnected && state.activeWorldId === worldId
            ? pictures.catalogueView(state, 'relief', worldId) : null;
          return relief ? { view: relief, projection: layer.dataset.projection || 'equirectangular' } : null;
        });
      }
    }

    /* The dossier's body beside its infobox. The infobox carries the first
       section when that section is facts alone; the body then starts at the
       second. Also used for every page of a printed kind. */
    function articleBodyHtml(draw, dossier) {
      const infobox = draw.infoboxHtml(dossier, { mapSrc: onBody(worldMapUrl(view.worldId), dossier.ring_id) });
      const moved = infobox && infoboxSection(dossier);
      const shown = moved ? { ...dossier, sections: dossier.sections.slice(1) } : dossier;
      return {
        armsInInfobox: infobox.includes('gazetteer-infobox-arms'),
        html: `<div class="gazetteer-article-body${infobox ? ' has-infobox' : ''}">${infobox}<div class="manuscript-dossier">${draw.dossierHtml(shown, { yearFirst: Boolean(moved) })}</div></div>`,
      };
    }

    function remember(dossier) {
      if (!dossier?.id) return;
      const row = { id: dossier.id, name: dossier.name || dossier.id, kind_label: dossier.kind_label || '' };
      view.history = [row, ...view.history.filter(item => item.id !== row.id)].slice(0, HISTORY_LENGTH);
    }

    function openRandom() {
      const rows = (view.index?.entries || []).filter(row => row.id !== view.entryId && shownHere(row));
      if (!rows.length) return null;
      view.query = '';
      return open(rows[Math.floor(Math.random() * rows.length)].id);
    }

    function browseKind(kind) {
      leaveEntry();
      Object.assign(view, { kind: String(kind || ''), group: '', query: '' });
      render();
      reveal(host()?.querySelector?.('.gazetteer-az-head h4') || host()?.querySelector?.('.gazetteer-head'));
    }

    function goHome() {
      leaveEntry();
      Object.assign(view, { kind: '', group: '', query: '' });
      render();
      reveal(doc.getElementById?.('gazetteer-search'), { focus: true });
    }

    /* The index arriving late redraws the page while the author may be on
       one of its controls; the keyboard keeps its place through it. */
    function redrawInPlace() {
      const target = host();
      if (target) Helpers.keepFocus(target, render);
      else render();
    }

    function render() {
      if (!active()) return;
      const target = host();
      if (!target) return;
      const worldId = forWorld();
      if (!worldId) {
        target.innerHTML = '<div class="empty-state"><p data-i18n="Open a world to read its gazetteer.">Open a world to read its gazetteer.</p></div>';
        return;
      }
      // The Compendium side search box searches the gazetteer too while this
      // view is showing; a fresh query there replaces the open dossier.
      const sideQuery = String(state.codexSearchQuery || '');
      if (sideQuery !== view.sideQuery) {
        view.sideQuery = sideQuery;
        view.query = sideQuery;
        if (sideQuery) leaveEntry();
      }
      // A refresh after a rename or a lore save replaces the world record,
      // so the open page is read again rather than left with its old name.
      if (view.dossier && view.entryId && view.dossierWorld !== state.activeWorldData) {
        const id = view.entryId;
        view.dossierWorld = state.activeWorldData;
        Promise.resolve().then(() => {
          if (active() && state.activeWorldId === worldId && view.entryId === id) open(id);
        });
      }
      const draw = paint();
      const dossier = view.dossier;
      const worldName = view.index?.world || '';
      const parts = [`<div class="gazetteer-view">
        <div class="gazetteer-head">
          <span class="eyebrow">${escapeHtml(t('Gazetteer'))}${worldName ? ` · ${escapeHtml(worldName)}` : ''}</span>
          <input id="gazetteer-search" type="search" value="${escapeHtml(view.query)}" placeholder="Find a city, realm, river, range, sea, biome, tongue…" aria-label="Search the gazetteer" autocomplete="off" data-i18n-attrs="placeholder aria-label">
          <div class="gazetteer-tools">
            <div class="manuscript-side-groups" id="gazetteer-groups" role="group" aria-label="Narrow the search" data-i18n-attrs="aria-label">${draw.groupsHtml(view.group)}</div>
            <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="random"${view.index?.entries?.length ? '' : ' disabled'}>${escapeHtml(t('Random page'))}</button>
          </div>
          ${!dossier && !view.loading && !view.error && !view.kind && !view.query.trim() && !view.group
            ? `${pinsHtml()}${draw.historyHtml(view.history)}${draw.kindsHtml(view.index?.kinds)}${loreTags(view.index?.entries).length ? tagFilterHtml(loreTags(view.index?.entries), 'data-compendium-tag') : ''}` : ''}
          <ul id="gazetteer-results" class="manuscript-side-results"></ul>
        </div>`];
      if (view.loading) {
        parts.push('<p class="ms-note gazetteer-status" role="status" data-i18n="Reading the world…">Reading the world…</p>');
      } else if (view.error) {
        parts.push(`<p class="ms-note gazetteer-status" role="status">${escapeHtml(view.error)}</p>`);
      } else if (dossier) {
        const kindInfo = (view.index?.kinds || []).find(row => row.id === dossier.kind);
        const body = articleBodyHtml(draw, dossier);
        parts.push(`<article class="gazetteer-article">
          ${draw.crumbsHtml(dossier, kindInfo)}
          <header>
            ${draw.headerHtml(dossier, { arms: !body.armsInInfobox })}
            ${tagsStripHtml(dossier)}
            ${pageActionsHtml(dossier)}
            ${view.worldId && ['cities', 'regionplaces'].includes(dossier.kind) ? placeRowHtml(dossier, view.worldId) : ''}
            ${capitalActionHtml(dossier)}
            ${view.worldId && ['cities', 'regionplaces'].includes(dossier.kind) ? cityAreaHtml(dossier) : ''}
            ${view.worldId ? cityGroundHtml(dossier) : ''}
          </header>
          ${body.html}
          <div id="gazetteer-page"></div>
          ${draw.pagerHtml(neighboursInKind(view.index, dossier.id), t(kindInfo?.label || dossier.kind_label || ''))}
        </article>`);
      } else if (view.kind && !view.query.trim()) {
        const kindInfo = (view.index?.kinds || []).find(row => row.id === view.kind);
        const every = (view.index?.entries || []).filter(row => row.kind === view.kind && shownHere(row));
        // Every kind is narrowed by its tags (world/author_tags.py).
        const tags = entryTags(every);
        if (view.tag && !tags.some(row => sameTag(row.tag, view.tag))) view.tag = '';
        const rows = view.tag ? every.filter(row => (row.tags || []).some(tag => sameTag(tag, view.tag))) : every;
        if (tags.length) parts.push(tagFilterHtml(tags, 'data-gazetteer-tag'));
        parts.push(rows.length ? draw.alphabetHtml(kindInfo || { label: view.kind }, rows)
          : '<p class="ms-note gazetteer-status" role="status" data-i18n="Reading the world…">Reading the world…</p>');
      } else if (!view.query.trim() && !view.group) {
        parts.push(`<div class="gazetteer-start">${draw.quickStartHtml(view.index)}</div>`);
      }
      parts.push('</div>');
      target.innerHTML = parts.join('');
      addSectionEdits(target, dossier);
      if (dossier) globalThis.CartovoxRecords?.dossier(target, dossier, state);
      if (dossier?.kind === 'realms' && typeof decorateRenames === 'function') decorateRenames(target);
      // A world without a relief sheet (an import still reading) shows its
      // infobox without the locator rather than a broken picture.
      target.querySelectorAll?.('.gazetteer-locator img')?.forEach?.(img => img.addEventListener('error', () => {
        img.closest('.gazetteer-locator')?.remove();
      }, { once: true }));
      paintWorldTiles(target);
      renderResults();
      renderPage();
      if (indexStale(worldId)) loadIndex().then(() => { if (active() && state.activeWorldId === worldId) redrawInPlace(); });
    }

    /* The A–Z list's own filter: rows stay in their letters, and letters
       with nothing to show fold away while the author types. */
    function filterAlphabet(input) {
      const list = host()?.querySelector?.('[data-gazetteer-az]');
      if (!list) return;
      const needle = String(input?.value || '').trim().toLowerCase();
      let shown = 0;
      for (const group of list.querySelectorAll?.('.gazetteer-az-letter') || []) {
        let visible = 0;
        for (const item of group.querySelectorAll?.('li') || []) {
          const match = !needle || (item.textContent || '').toLowerCase().includes(needle);
          item.hidden = !match;
          if (match) visible += 1;
        }
        group.hidden = visible === 0;
        if (needle && visible) group.open = true;
        shown += visible;
      }
      const status = list.querySelector?.('[data-gazetteer-az-status]');
      if (status) {
        status.hidden = !needle || shown > 0;
        status.textContent = needle && !shown ? t('Nothing matches that.') : '';
      }
    }

    function foldAlphabet(open) {
      for (const group of host()?.querySelectorAll?.('.gazetteer-az-letter') || []) group.open = Boolean(open);
    }

    function onClick(event) {
      const target = host();
      hidePreview();
      const more = event.target?.closest?.('[data-gazetteer-more]');
      if (more && target?.contains?.(more)) {
        if (more.getAttribute('aria-expanded') === 'true') closeMore();
        else openMore();
        return true;
      }
      // An item chosen from the More menu closes it, the focus back on More
      // (its own work may then move it on), then does its work.
      if (event.target?.closest?.('.gazetteer-more-items')) closeMore({ focus: true });
      const fold = event.target?.closest?.('[data-gazetteer-az-fold]');
      if (fold && target?.contains?.(fold)) {
        foldAlphabet(fold.dataset.gazetteerAzFold === 'open');
        return true;
      }
      if (jumpToSection(event, target)) return true;
      const say = event.target?.closest?.('[data-tongue-say-go]');
      if (say && target?.contains?.(say)) {
        sayInTongue({ worldId: view.worldId, ringId: view.dossier?.ring_id, button: say, escapeHtml });
        return true;
      }
      // The Compendium's home and the pager open entries from any page.
      const opener = event.target?.closest?.('[data-compendium-open], [data-gazetteer-open]');
      if (opener && target?.contains?.(opener)) {
        view.query = '';
        show(opener.dataset.compendiumOpen || opener.dataset.gazetteerOpen);
        return true;
      }
      const openTag = event.target?.closest?.('[data-gazetteer-tag-open]');
      if (openTag && target?.contains?.(openTag)) {
        context.openTag?.(openTag.dataset.gazetteerTagOpen);
        return true;
      }
      if (event.target?.closest?.('[data-gazetteer-tag-edit]') && target?.contains?.(event.target)) {
        editTags(view.dossier);
        return true;
      }
      const tagLink = event.target?.closest?.('[data-gazetteer-tag], [data-compendium-tag]');
      if (tagLink && target?.contains?.(tagLink)) {
        const tag = tagLink.dataset.gazetteerTag ?? tagLink.dataset.compendiumTag ?? '';
        if (!active()) { switchTab('dossier'); selectView('gazetteer'); }
        // The Compendium's home lists the author's lore by tag, so its chips
        // open the lore shelf; a kind's own chips narrow that kind.
        if (tagLink.dataset.compendiumTag !== undefined && view.kind !== 'lore') browseKind('lore');
        view.tag = tag && !sameTag(tag, view.tag) ? tag : (tagLink.dataset.compendiumTag !== undefined ? tag : '');
        render();
        host()?.querySelector?.(`[data-gazetteer-tag="${String(view.tag).replace(/["\\]/g, '\\$&')}"]`)?.focus?.({ preventScroll: true });
        return true;
      }
      const kindLink = event.target?.closest?.('[data-gazetteer-kind], [data-compendium-kind]');
      if (kindLink && target?.contains?.(kindLink)) {
        const kind = kindLink.dataset.gazetteerKind || kindLink.dataset.compendiumKind;
        if (!active()) { switchTab('dossier'); selectView('gazetteer'); }
        browseKind(kind);
        if (indexStale(forWorld())) loadIndex().then(() => { if (active() && view.kind === kind) redrawInPlace(); });
        return true;
      }
      const scopeToggle = event.target?.closest?.('[data-compendium-action="planet"]');
      if (scopeToggle && target?.contains?.(scopeToggle)) {
        view.planetWorld = regionHome() ? view.indexWorld : null;
        const page = scopeToggle.closest('.compendium-home')?.parentElement;
        if (page) {
          decoratePage(page, 'overview');
          page.querySelector?.('[data-compendium-action="planet"]')?.focus?.({ preventScroll: true });
        }
        return true;
      }
      if (event.target?.closest?.('[data-compendium-action="random"]') && target?.contains?.(event.target)) {
        if (!active()) { switchTab('dossier'); selectView('gazetteer'); }
        loadIndex().then(() => openRandom());
        return true;
      }
      const letter = event.target?.closest?.('[data-gazetteer-letter]');
      if (letter && target?.contains?.(letter)) {
        const section = [...(target.querySelectorAll?.('.gazetteer-az-letter') || [])]
          .find(node => node.dataset.letter === letter.dataset.gazetteerLetter);
        reveal(section?.querySelector?.('button') || section, { focus: true });
        return true;
      }
      const entry = event.target?.closest?.('[data-gazetteer-id]');
      if (entry && target?.contains?.(entry)) {
        view.query = '';
        open(entry.dataset.gazetteerId);
        return true;
      }
      const wiki = event.target?.closest?.('[data-wikilink]');
      if (wiki && target?.contains?.(wiki)) {
        event.preventDefault();
        const id = resolveName(wiki.getAttribute('data-wikilink'));
        if (id) { view.query = ''; open(id); }
        return true;
      }
      const group = event.target?.closest?.('[data-gazetteer-group]');
      if (group && target?.contains?.(group)) {
        view.group = String(group.dataset.gazetteerGroup || '');
        view.kind = '';
        if (view.entryId || view.error || group.classList?.contains?.('gazetteer-crumb')) { leaveEntry(); render(); }
        else renderResults();
        return true;
      }
      const page = event.target?.closest?.('[data-open-page]');
      if (page && target?.contains?.(page)) {
        loadPage({ title: page.textContent || '', path: page.dataset.openPage, label: '' }, sequence, { show: true });
        return true;
      }
      const character = event.target?.closest?.('[data-add-character]');
      if (character && target?.contains?.(character)) {
        addCharacter(character.dataset.addCharacter, character.dataset.characterTongue, character, character.dataset.characterPronouns);
        return true;
      }
      const chronicle = event.target?.closest?.('[data-gazetteer-chronicle]');
      if (chronicle && target?.contains?.(chronicle) && typeof openChronicleEvent === 'function') {
        Promise.resolve(openChronicleEvent(chronicle.dataset.gazetteerChronicle, chronicle.dataset.chronicleBranch || 'canon'))
          .catch(error => announce(error?.message || String(error)));
        return true;
      }
      const roll = event.target?.closest?.('[data-gazetteer-roll]');
      if (roll && target?.contains?.(roll)) {
        rollTable(roll.dataset.gazetteerRoll);
        return true;
      }
      const action = event.target?.closest?.('[data-gazetteer-action]');
      if (action && target?.contains?.(action)) {
        const kind = action.dataset.gazetteerAction;
        if (kind === 'copy') copyBrief();
        else if (kind === 'make-rumours') makeRumours(action);
        else if (kind === 'pin') togglePin(view.dossier);
        else if (kind === 'print') printArticle();
        else if (kind === 'print-list') printList();
        else if (kind === 'print-kind') printKind(action);
        else if (kind === 'random') openRandom();
        else if (kind === 'home') goHome();
        else if (kind === 'species-map' && view.dossier?.species_map) showSpecies?.(view.dossier.species_map);
        else if (kind === 'map' && view.dossier?.region_map && globalThis.AtlasContinentMaps?.instance) {
          showOnRegion(view.dossier);
        } else if (kind === 'map' && view.dossier?.location && typeof focusMap === 'function') {
          // A marker on the spot: a writer looking for "the highest peak"
          // should not have to find the middle of the screen.
          const targetRing = view.dossier.ring_id || '';
          const activeRing = state.activeWorldData?.ring_system?.active_ring_id || '';
          const focusNow = () => focusMap(view.dossier.location.lat, view.dossier.location.lon, {
            label: view.dossier.name || '', detail: view.dossier.subtitle || '',
            glyph: { 'extremes:highest': '▲', 'extremes:deepest': '▼' }[view.dossier.id] || '',
          });
          if (targetRing && targetRing !== activeRing && globalThis.AtlasFlatWorldMap?.instance?.switchRing) {
            Promise.resolve(globalThis.AtlasFlatWorldMap.instance.switchRing(targetRing)).then(focusNow, focusNow);
          } else {
            focusNow();
          }
        } else if (kind === 'child-map' && view.dossier?.child_map && typeof openChildMap === 'function') {
          openChildMap(view.dossier.child_map.region_id, view.dossier.child_map.name, action);
        } else if (kind === 'edit' && view.dossier?.edit && typeof editEntry === 'function') {
          const dossier = view.dossier;
          editOnSheet(dossier, () => editEntry(dossier.edit, dossier));
        } else if (kind === 'describe-realms' && typeof openDescribeAll === 'function') {
          openDescribeAll('realms');
        } else if (kind === 'nations' && typeof openNations === 'function') {
          openNations();
        } else if (kind === 'write-lore' && loreTarget(view.dossier)) {
          const dossier = view.dossier;
          editOnSheet(dossier, (_world, id) => writeLore({ id, name: dossier.name || id }));
        } else if (kind === 'manuscript' && view.dossier && typeof openInManuscript === 'function') {
          openInManuscript(view.dossier.id);
        } else if ((kind === 'climate-chart' || kind === 'almanac') && view.dossier?.location) {
          globalThis.AtlasPlaceClimate?.open({
            document: doc, fetch: request, worldId: view.worldId,
            lat: view.dossier.location.lat, lon: view.dossier.location.lon,
            name: view.dossier.name || '', ringId: view.dossier.ring_id || '',
            units: globalThis.AtlasUnits?.current?.() || 'metric',
            view: kind === 'almanac' ? 'almanac' : 'chart',
          });
        } else if (kind === 'wake-volcano' && view.dossier?.location && typeof wakeVolcano === 'function') {
          wakeVolcano({ id: String(view.dossier.id).split(':').pop(), name: view.dossier.name || '',
            lat: view.dossier.location.lat, lon: view.dossier.location.lon });
        } else if (kind === 'food-web' && view.dossier && view.worldId) {
          const [entryKind, entryId] = String(view.dossier.id).split(':');
          globalThis.AtlasFoodWeb?.open({
            document: doc, fetch: request, worldId: view.worldId,
            ...(entryKind === 'biomes' ? { biome: entryId } : { species: entryId }),
          });
        } else if (kind === 'realm-dashboard' && view.dossier && view.worldId) {
          globalThis.AtlasRealmDashboard?.open({
            document: doc, fetch: request, worldId: view.worldId,
            realm: String(view.dossier.id).split(':')[1], name: view.dossier.name || '',
          });
        } else if (kind === 'foodways' && view.dossier && view.worldId) {
          downloadFoodways(action.dataset.format === 'md' ? 'md' : 'pdf');
        } else if (kind === 'props' && view.dossier && view.worldId) {
          const dossier = view.dossier;
          editOnSheet(dossier, (worldId, id) => {
            const key = id.slice(id.indexOf(':') + 1);
            const character = dossier.kind === 'characters';
            globalThis.AtlasPropsStudio?.open({
              document: doc, fetch: request, worldId, kind: character ? 'wanted' : 'broadsheet',
              ...(character ? { subject: `character:${key}` } : { place: key }),
            });
          });
        } else if (kind === 'token-composer' && view.dossier && view.worldId) {
          const dossier = view.dossier;
          editOnSheet(dossier, (worldId, id) => {
            const isRealm = dossier.kind === 'realms';
            globalThis.AtlasTokenComposer?.open({
              worldId, subjectKind: isRealm ? 'realm' : 'character',
              subjectKey: (isRealm && dossier.edit?.id) || id.slice(id.indexOf(':') + 1),
              subjectName: dossier.name || '', contentKind: isRealm ? 'realm_arms' : 'monogram',
            });
            globalThis.CartovoxRecords?.visit(doc.getElementById('token-composer-dialog'), state, dossier.id, 'token');
          });
        } else if (kind === 'make-capital') {
          makeCapital(action);
        } else if (kind === 'city-area') {
          saveCityArea(action);
        } else if (kind === 'city-ground') {
          refreshCityGround(action);
        } else if (kind === 'city-ground-back') {
          refreshCityGround(action, true);
        } else if (kind === 'back') back();
        return true;
      }
      return false;
    }

    /* Printing: the page (or pages) alone on paper, through the print
       dialog, which also saves a PDF. Controls go; chips become words;
       folded sections open. The copy is removed once the dialog closes. */
    async function printHtml(html, title = '') {
      const win = context.window || globalThis;
      doc.getElementById?.('compendium-print-root')?.remove?.();
      const root = doc.createElement('div');
      root.id = 'compendium-print-root';
      root.className = 'dossier-content compendium-print';
      root.innerHTML = `${title ? `<h1 class="compendium-print-title">${escapeHtml(title)}</h1>` : ''}${html}`;
      root.querySelectorAll('details').forEach(node => { node.open = true; });
      root.querySelectorAll('button.ms-chip, button.gazetteer-az-entry').forEach(node => {
        const words = doc.createElement('span');
        words.className = node.className;
        words.append(...node.childNodes);
        node.replaceWith(words);
      });
      root.querySelectorAll('button, a.btn, .manuscript-side-page-actions, .place-actions, .ms-jump, '
        + '.gazetteer-pager, .gazetteer-crumbs, .gazetteer-az-letters, .gazetteer-az-actions, #gazetteer-page:empty, '
        + '.codex-page-actions, .gazetteer-head, input, select, textarea')
        .forEach(node => node.remove());
      doc.body.appendChild(root);
      doc.body.classList.add('compendium-printing');
      const finish = () => {
        root.remove();
        doc.body.classList.remove('compendium-printing');
        win.removeEventListener?.('afterprint', finish);
      };
      win.addEventListener?.('afterprint', finish);
      // A lazy picture in a hidden copy never loads: load them all now, and
      // print after a few seconds whatever has not arrived.
      const pictures = [...root.querySelectorAll('img')].map(img => {
        img.loading = 'eager';
        return img.decode?.().catch(() => {});
      });
      await Promise.race([Promise.all(pictures), new Promise(done => win.setTimeout(done, PRINT_WAIT_MS))]);
      win.print?.();
      return root;
    }

    function printArticle() {
      const article = host()?.querySelector?.('.gazetteer-article');
      if (!article) return null;
      return printHtml(article.outerHTML);
    }

    function printList() {
      const list = host()?.querySelector?.('.gazetteer-az');
      if (!list) return null;
      return printHtml(list.outerHTML, view.index?.world || '');
    }

    /* Whatever the Compendium shows, on paper: a gazetteer page or list as
       above, any other page (History, the Overview) as it reads, without its
       controls. */
    function printView() {
      if (active() && host()?.querySelector?.('.gazetteer-article')) return printArticle();
      if (active() && host()?.querySelector?.('.gazetteer-az')) return printList();
      const target = host();
      if (!target) return null;
      return printHtml(target.innerHTML);
    }

    /* Every page of one kind, each on its own sheet. Read a few at a time;
       the button counts them in. */
    async function printKind(button) {
      const worldId = forWorld();
      const rows = alphabetical((view.index?.entries || []).filter(row => row.kind === view.kind && shownHere(row)))
        .flatMap(([, list]) => list);
      if (!worldId || !rows.length || rows.length > PRINT_KIND_LIMIT) return null;
      const label = button?.textContent || '';
      if (button) button.disabled = true;
      const pages = new Array(rows.length);
      let done = 0;
      let next = 0;
      const worker = async () => {
        while (next < rows.length) {
          const at = next++;
          const id = rows[at].id;
          let dossier = preview.dossiers.get(id);
          if (!dossier) {
            const result = await json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(id)}`)
              .catch(() => ({ ok: false }));
            dossier = result.ok && Array.isArray(result.body?.sections) ? result.body : null;
            if (dossier) preview.dossiers.set(id, dossier);
          }
          if (dossier) {
            const draw = paint(dossier);
            pages[at] = `<article class="gazetteer-article compendium-print-page"><header>${draw.headerHtml(dossier, { arms: false, voice: false })}</header>${articleBodyHtml(draw, dossier).html}</article>`;
          }
          done += 1;
          if (button) button.textContent = t('Reading {done} of {count}…', { done, count: rows.length });
        }
      };
      try {
        await Promise.all([worker(), worker(), worker()]);
        if (state.activeWorldId !== worldId) return null;
        const kindInfo = (view.index?.kinds || []).find(row => row.id === view.kind);
        return await printHtml(pages.filter(Boolean).join(''),
          `${view.index?.world || ''} · ${t(kindInfo?.label || view.kind)}`);
      } finally {
        if (button) { button.disabled = false; button.textContent = label; }
      }
    }

    /* Hover cards for links to entries ([[links]], chips, the pager and the
       home map's realms): the entry's kind, name and line at once, its arms
       and first facts when its dossier has been read. */
    function previewIdOf(node) {
      if (!node) return '';
      const set = node.dataset || {};
      if (set.gazetteerId || set.gazetteerOpen || set.compendiumOpen) {
        return set.gazetteerId || set.gazetteerOpen || set.compendiumOpen;
      }
      return set.wikilink ? (resolveName(set.wikilink) || '') : '';
    }

    function previewCard() {
      if (preview.card?.isConnected) return preview.card;
      const card = doc.createElement('div');
      card.id = 'gazetteer-preview';
      card.className = 'gazetteer-preview';
      card.setAttribute('role', 'tooltip');
      card.hidden = true;
      doc.body.appendChild(card);
      preview.card = card;
      return card;
    }

    function previewHtml(id) {
      const entry = (view.index?.entries || []).find(row => row.id === id);
      const dossier = preview.dossiers.get(id) || (view.dossier?.id === id ? view.dossier : null);
      if (!entry && !dossier) return '';
      const said = dossier ? sayAll(dossier) : null;
      const card = !said && preview.cards.has(id) ? sayAll(preview.cards.get(id)) : null;
      const name = said?.name || entry?.name || '';
      const kind = said?.kind_label || entry?.kind_label || '';
      const subtitle = said?.subtitle || subtitleOf(entry);
      const arms = card ? (card.arms ? { path: card.arms } : null) : (said?.figures || []).find(row => row.kind === 'arms');
      const armsSrc = arms ? onBody(figureUrl(view.worldId, arms.path), dossier?.ring_id || entry?.ring_id) : null;
      const facts = card ? card.facts || [] : (said ? (infoboxSection(said) || said.sections?.[0]) : null)?.facts || [];
      return `${armsSrc ? `<img class="gazetteer-preview-arms" src="${escapeHtml(armsSrc)}" alt="">` : ''}
        <p class="gazetteer-preview-kind">${escapeHtml(t(kind))}</p>
        <p class="gazetteer-preview-name">${escapeHtml(name)}</p>
        ${subtitle ? `<p class="gazetteer-preview-line">${escapeHtml(subtitle)}</p>` : ''}
        ${facts.length ? `<dl>${facts.slice(0, 3).map(fact => `<div><dt>${escapeHtml(fact.label)}</dt><dd>${escapeHtml(factValue(fact))}</dd></div>`).join('')}</dl>` : ''}`;
    }

    function placePreview(card, node) {
      const win = context.window || globalThis;
      const box = node.getBoundingClientRect();
      const width = card.offsetWidth || 320;
      const height = card.offsetHeight || 160;
      const room = win.innerHeight || 800;
      const top = box.bottom + 8 + height < room ? box.bottom + 8 : Math.max(8, box.top - height - 8);
      const left = Math.max(8, Math.min(box.left, (win.innerWidth || 1200) - width - 8));
      card.style.setProperty('--preview-top', `${Math.round(top)}px`);
      card.style.setProperty('--preview-left', `${Math.round(left)}px`);
    }

    function showPreview(node, id) {
      const html = previewHtml(id);
      if (!html || !node.isConnected) return;
      const card = previewCard();
      card.innerHTML = html;
      card.hidden = false;
      preview.id = id;
      node.setAttribute('aria-describedby', card.id);
      placePreview(card, node);
      if (preview.dossiers.has(id) || preview.cards.has(id) || !view.worldId || typeof request !== 'function') return;
      const worldId = view.worldId;
      json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(id)}`).then(result => {
        if (!result.ok || !Array.isArray(result.body?.sections) || view.worldId !== worldId) return;
        preview.dossiers.set(id, result.body);
        if (preview.id === id && preview.node === node && !card.hidden) {
          card.innerHTML = previewHtml(id);
          placePreview(card, node);
        }
      }).catch(() => {});
    }

    function hidePreview() {
      const win = context.window || globalThis;
      if (preview.timer) win.clearTimeout(preview.timer);
      preview.timer = 0;
      preview.node?.removeAttribute?.('aria-describedby');
      preview.node = null;
      preview.id = '';
      if (preview.card) preview.card.hidden = true;
    }

    function onPreviewOver(event) {
      const node = event.target?.closest?.(PREVIEW_LINKS);
      if (node === preview.node) return;
      hidePreview();
      if (!node || !host()?.contains?.(node)) return;
      const id = previewIdOf(node);
      if (!id) return;
      const win = context.window || globalThis;
      preview.node = node;
      preview.timer = win.setTimeout(() => {
        preview.timer = 0;
        if (preview.node === node) showPreview(node, id);
      }, PREVIEW_DELAY_MS);
    }

    function onPreviewOut(event) {
      if (!preview.node) return;
      const into = event.relatedTarget;
      if (into && preview.node.contains?.(into)) return;
      hidePreview();
    }

    function onPreviewKey(event) {
      if (moreKeys(event)) return;
      if (event.key === 'Escape' && preview.card && !preview.card.hidden) hidePreview();
    }

    /* The Compendium's front page: the world's map with its realms on it,
       a realm to start with, what changed lately and the shelves to browse.
       Set in above the Overview's own text after each render. */
    /* Each realm's ground on the home map, from the political map's realm
       field traced as outlines (world/realm_shapes.py, the same shapes the
       World map tints by relations). A shaded area opens its realm's page
       and shows its card like any other link; the pins over them stay the
       keyboard's way in, so the areas are left out of the tab order. */
    const homeAreas = { shapes: null, key: '', loading: null };
    const REALM_TONES = 6;

    function homeProjection() {
      return state.activeWorldData?.flat_world ? 'equirectangular' : HOME_PROJECTION;
    }

    function realmAreasHtml(shapes) {
      const realms = (shapes?.realms || []).filter(row => row.key && Array.isArray(row.rings) && row.rings.length);
      if (!realms.length) return '';
      const paths = realms.map((row, at) => {
        const d = row.rings.map(ring => homeRingPath(ring, homeProjection())).join('');
        return `<path class="compendium-home-realm" data-tone="${at % REALM_TONES}" data-compendium-open="realms:${escapeHtml(row.key)}" d="${d}"><title>${escapeHtml(row.name || '')}</title></path>`;
      }).join('');
      return `<svg class="compendium-home-realms" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" focusable="false">${paths}</svg>`;
    }

    function loadRealmAreas(worldId) {
      const key = `${worldId}\n${currentRevision()}`;
      if (homeAreas.key === key) return homeAreas.loading || Promise.resolve(homeAreas.shapes);
      homeAreas.key = key;
      homeAreas.shapes = null;
      homeAreas.loading = json(`/api/worlds/${encodeURIComponent(worldId)}/realm-shapes`).then(result => {
        if (homeAreas.key !== key) return null;
        homeAreas.shapes = result.ok && Array.isArray(result.body?.realms) ? result.body : { realms: [] };
        return homeAreas.shapes;
      }).catch(() => null).finally(() => { if (homeAreas.key === key) homeAreas.loading = null; });
      return homeAreas.loading;
    }

    /* A region world's Compendium reads its region: its home page, shelf
       counts and lists hold what lies in the region (index.region,
       in_region), until "Show the planet" turns to the hidden planet it was
       cut from (QA116S turn 5). Host pages open either way. */
    const regionHome = () => Boolean(view.index?.region) && view.planetWorld !== view.indexWorld;
    const shownHere = row => !regionHome() || row.in_region !== false;

    function homeHtml() {
      const draw = paint();
      const entries = view.index?.entries || [];
      const region = regionHome();
      // A region world's realms are those its region holds (in_region).
      const realms = entries.filter(row => row.kind === 'realms' && shownHere(row));
      const mapSrc = region ? view.index.region.picture : worldMapUrl(view.worldId, homeProjection());
      const worldName = view.index?.world || state.activeWorldData?.name || '';
      const pins = region ? '' : realms.filter(row => Number.isFinite(row.lat) && Number.isFinite(row.lon)).map(row => {
        const point = homeMapPoint(row.lon, row.lat, homeProjection());
        return `<button type="button" class="compendium-home-pin" data-tip="${escapeHtml(t('Read the Compendium page for {name}.', {name: row.name}))}" data-compendium-open="${escapeHtml(row.id)}" style="--x:${point.x}%;--y:${point.y}%"><span>${escapeHtml(row.name)}</span></button>`;
      }).join('');
      const map = mapSrc ? `<figure class="compendium-home-map">
          <div class="compendium-home-map-frame"><img src="${escapeHtml(mapSrc)}" alt="${escapeHtml(t('Map of {name}', { name: worldName }))}">${region ? '' : `<div class="tile-picture" data-world-tiles data-projection="${homeProjection()}" aria-hidden="true"></div>${realmAreasHtml(homeAreas.shapes)}`}${pins}</div>
          <figcaption>${escapeHtml(region ? t('The region, as built.') : realms.length ? t('Choose a realm on the map to read its page.') : t('The world, as built.'))}</figcaption>
        </figure>` : '';
      const scope = view.index?.region ? `<p class="compendium-home-scope"><button type="button" class="btn btn-ghost btn-sm" data-compendium-action="planet" data-tip="${escapeHtml(region ? t('Show the planet this region lies on') : t('Back to the region this world is about'))}">${escapeHtml(region ? t('Show the planet') : t('Back to the region'))}</button></p>` : '';
      const day = Math.floor(Date.now() / 86400000);
      const featured = realms.length ? realms[day % realms.length] : null;
      const featuredHtml = featured ? `<article class="compendium-home-featured" data-featured="${escapeHtml(featured.id)}">
          <p class="eyebrow">${escapeHtml(t('Featured realm'))}</p>
          <div class="compendium-home-featured-arms"></div>
          <h3>${escapeHtml(featured.name)}</h3>
          ${featured.subtitle ? `<p>${escapeHtml(subtitleOf(featured))}</p>` : ''}
          <button type="button" class="btn btn-ghost btn-sm" data-tip="${escapeHtml(t('Read the Compendium page for {name}.', {name: featured.name}))}" data-compendium-open="${escapeHtml(featured.id)}">${escapeHtml(t('Read the page'))}</button>
        </article>` : '';
      const revisions = [...(state.activeWorldData?.manifest?.revisions || [])].reverse().slice(0, 5);
      const recent = revisions.length ? `<section class="compendium-home-recent"><h3>${escapeHtml(t('Recent changes'))}</h3><ol>${revisions.map(row => {
        // The date as a reader of the interface language writes it (web/formatting.js).
        const when = row.created_at ? (globalThis.AtlasFormatting?.dateText(row.created_at, { day: 'numeric', month: 'short', year: 'numeric' })
          ?? new Date(row.created_at * 1000).toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.(), { day: 'numeric', month: 'short', year: 'numeric' })) : '';
        return `<li><span>${escapeHtml(row.i18n?.label ? sayAll(row).label : t(row.label || row.kind || ''))}</span>${when ? `<small>${escapeHtml(when)}</small>` : ''}</li>`;
      }).join('')}</ol></section>` : '';
      const shelfCount = kind => (region ? Number(kind.region_count) || 0 : kind.count);
      const shelves = (view.index?.kinds || []).filter(kind => shelfCount(kind) && kind.id !== 'world' && kind.group !== 'world')
        .sort((a, b) => shelfCount(b) - shelfCount(a)).slice(0, 8);
      const browse = `<section class="compendium-home-browse"><h3>${escapeHtml(t('Browse'))}</h3><div class="ms-chips">${shelves.map(kind =>
        `<button type="button" class="ms-chip" data-tip="${escapeHtml(t('Browse the Compendium entries for {name}.', {name: t(kind.label)}))}" data-compendium-kind="${escapeHtml(kind.id)}">${escapeHtml(t(kind.label))}<small>${escapeHtml(String(shelfCount(kind)))}</small></button>`).join('')}
        <button type="button" class="ms-chip" data-tip="Read a randomly chosen entry from this world’s Compendium." data-compendium-action="random">${escapeHtml(t('Random page'))}</button></div>${loreTags(entries).length ? tagFilterHtml(loreTags(entries), 'data-compendium-tag') : ''}${pinsHtml('data-compendium-open=')}${draw.historyHtml(view.history).replaceAll('data-gazetteer-id=', 'data-compendium-open=')}</section>`;
      return `${map}<div class="compendium-home-side">${scope}${featuredHtml}${recent}${browse}</div>`;
    }

    /* The long category pages (every realm on one page) point each entry at
       its own page, as an encyclopedia's "Main article" line does. */
    const HATNOTE_KINDS = Object.freeze({ realms: 'realms', cultures: 'cultures', places_of_power: 'powers',
      religions: 'religions' });

    function hatnotes(target, name) {
      const rows = (view.index?.entries || []).filter(row => row.kind === HATNOTE_KINDS[name]);
      if (!rows.length) return;
      for (const heading of target.querySelectorAll?.('h2') || []) {
        if (heading.nextElementSibling?.classList?.contains?.('codex-hatnote')) continue;
        const text = String(heading.textContent || '').trim();
        const row = rows.filter(item => item.name && text.startsWith(item.name))
          .sort((a, b) => b.name.length - a.name.length)[0];
        if (!row) continue;
        const note = doc.createElement('p');
        note.className = 'codex-hatnote';
        note.innerHTML = `${escapeHtml(t('Main page:'))} <button type="button" class="codex-hatnote-link" data-tip="${escapeHtml(t('Read the Compendium page for {name}.', {name: row.name}))}" data-compendium-open="${escapeHtml(row.id)}">${escapeHtml(row.name)}</button>`;
        heading.after(note);
      }
    }

    function decoratePage(target, name) {
      if (state.codexSearchQuery || !target) return;
      const worldId = forWorld();
      if (!worldId) return;
      if (HATNOTE_KINDS[name]) {
        if (!indexStale(worldId)) hatnotes(target, name);
        else {
          loadIndex().then(() => {
            if (state.activeCodexView === name && state.activeWorldId === worldId && target.isConnected) hatnotes(target, name);
          });
        }
        return;
      }
      if (name !== 'overview') return;
      target.querySelector?.('.compendium-home')?.remove?.();
      if (indexStale(worldId)) {
        loadIndex().then(() => {
          if (state.activeCodexView === 'overview' && state.activeWorldId === worldId && target.isConnected) decoratePage(target, name);
        });
        if (!view.index) return;
      }
      const home = doc.createElement('section');
      home.className = 'compendium-home';
      home.setAttribute('aria-label', t('Start reading'));
      home.innerHTML = homeHtml();
      const anchor = (globalThis.CartovoxReading?.hasVisited(worldId) && target.querySelector?.('a[href="#atlas-view-questions"]')?.closest('p')) || target.querySelector?.('[data-codex-page-actions]') || target.querySelector?.('h1');
      if (anchor) anchor.after(home); else target.prepend(home);
      home.querySelector('.compendium-home-map img')?.addEventListener('error', () => {
        home.querySelector('.compendium-home-map')?.remove();
      }, { once: true });
      paintWorldTiles(home);
      if (!regionHome() && !home.querySelector('.compendium-home-realms')) {
        loadRealmAreas(worldId)?.then?.(shapes => {
          const frame = home.querySelector('.compendium-home-map-frame');
          if (!shapes || !frame?.isConnected || frame.querySelector('.compendium-home-realms')) return;
          (frame.querySelector('[data-world-tiles]') || frame.querySelector('img'))
            ?.insertAdjacentHTML('afterend', realmAreasHtml(shapes));
        });
      }
      // The featured realm's arms come with its dossier. Not while the home
      // is drawn from the index before a rebuild: its realms may be gone,
      // their arms with them; the fresh index draws the home again.
      const featured = home.querySelector('[data-featured]');
      const id = featured?.dataset?.featured;
      if (!id || indexStale(worldId)) return;
      const fill = dossier => {
        const arms = (dossier?.figures || []).find(row => row.kind === 'arms');
        const src = arms ? onBody(figureUrl(worldId, arms.path), dossier?.ring_id) : null;
        const slot = featured.querySelector('.compendium-home-featured-arms');
        if (src && slot) slot.innerHTML = `<img src="${escapeHtml(src)}" alt="${escapeHtml(sayAll(arms).label || '')}">`;
      };
      if (preview.dossiers.has(id)) { fill(preview.dossiers.get(id)); return; }
      // The index may already be visible while its lighter pointer cards are
      // still arriving. An absent coat of arms is also a complete card.
      const revision = currentRevision();
      loadCards(worldId, revision).then(async () => {
        if (!featured.isConnected || state.activeWorldId !== worldId || currentRevision() !== revision) return;
        const card = preview.cards.get(id);
        if (card) {
          if (card.arms) fill({ ring_id: card.ring_id, figures: [{ kind: 'arms', path: card.arms,
            label: t('Arms of {name}', { name: featured.querySelector('h3')?.textContent || '' }) }] });
          return;
        }
        const result = await json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(id)}`);
        if (!result.ok || !Array.isArray(result.body?.sections) || state.activeWorldId !== worldId
            || currentRevision() !== revision) return;
        preview.dossiers.set(id, result.body);
        if (featured.isConnected) fill(result.body);
      }).catch(() => {});
    }

    /* A region world's place or division on its own region map: the
       region opens (or stays open) and the place's card opens over it. */
    async function showOnRegion(dossier) {
      const maps = globalThis.AtlasContinentMaps.instance;
      const [region, level] = String(dossier.region_map).split(':');
      await globalThis.switchTab?.('studio');
      const current = maps.current();
      if (!current || current.region !== region || current.level !== level) {
        if (!await maps.openRegion(region, level, { home: true })) return;
      }
      const at = dossier.region_at;
      if (Array.isArray(at) && at.length === 2) maps.flyTo(at[0], at[1]);
      // The back of a two-sided disc is a map of its own, with its own ids.
      maps.openCard(String(dossier.id).split(':').slice(1).join(':').replace(/^back:/, ''));
    }

    /* A name from a tongue's dossier becomes a character page (the book's
       own create_character), then its dossier opens. */
    async function addCharacter(name, tongue, button, pronouns = '') {
      const worldId = forWorld();
      if (!worldId || !name) return;
      try {
        // The button says it is working; on success the dossier replaces it.
        const { response, body } = await trackWork(async () => {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/manuscript`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'create_character', name, fields: { ...(tongue ? { tongue } : {}), ...(pronouns ? { pronouns } : {}) } }),
          });
          return { response: answer, body: await answer.json().catch(() => ({})) };
        }, { control: button, working: t('Making the page…'),
             notice: { title: t('Still making a page for {name}', { name }),
                       detail: t('The character page is being written into the world\'s Compendium.') } });
        if (!response.ok || !body.character) throw new Error(body.error || t('The character page could not be made.'));
        announce('completed', t('Character page made'), t('{name} now has a page under codex/characters, in {tongue}.', { name: body.character.name, tongue: tongue || t('this tongue') }));
        await loadIndex({ force: true });
        if (state.activeWorldId === worldId) await open(`characters:${body.character.id}`);
      } catch (error) {
        announce('failed', t('No character page made'), error.message);
        if (button) button.disabled = false;
      }
    }

    function onInput(event) {
      const input = event.target;
      if (input?.matches?.('[data-gazetteer-az-filter]')) {
        filterAlphabet(input);
        return;
      }
      if (!input || input.id !== 'gazetteer-search') return;
      view.query = String(input.value || '');
      if (view.entryId || view.error) {
        leaveEntry();
        // Keep the search input and its caret while replacing the previous result.
        const target = host();
        target?.querySelector?.('.gazetteer-article')?.remove();
        target?.querySelector?.('.gazetteer-status')?.remove();
      }
      renderResults();
    }

    async function editPage(id, section = '', from = null) {
      const worldId = forWorld();
      const editor = globalThis.AtlasDossierEditor;
      if (!worldId || !id || !editor?.open) return false;
      const index = await loadIndex();
      if (worldId !== state.activeWorldId) return false;
      const activeRing = state.activeWorldData?.ring_system?.active_ring_id;
      const resolved = /^(ring:|cities:|realms:|tongues:)/.test(id) ? id
        : index?.entries.find(row => row.kind === 'realms' && row.lore_id === id
          && (!row.ring_id || row.ring_id === activeRing))?.id;
      if (!resolved) return false;
      const ringId = /^ring:([^:]+):/.exec(resolved)?.[1] || activeRing;
      if (ringId && !await globalThis.AtlasFlatWorldMap?.instance?.switchRing(ringId, { worldId, restoreTab: false })) {
        announce('error', t('Could not switch to that ring.'));
        return false;
      }
      if (worldId !== state.activeWorldId) return false;
      await editor.open({worldId, id: sheetEntryId(resolved), ringId, index: ringId ? null : index, section, from,
        dossier: !ringId && view.entryId === resolved ? view.dossier : null});
      return true;
    }

    async function refreshEditedPage({detail: {worldId, id, ringId, family}}) {
      if (state.activeWorldId !== worldId) return;
      const qualifiedId = ringId ? `ring:${ringId}:${id}` : id;
      preview.dossiers.delete(id);
      preview.dossiers.delete(qualifiedId);
      globalThis.CartovoxReading?.edited(worldId, 'gazetteer', qualifiedId);
      if (family) preview.dossiers.clear();
      const entry = view.entryId;
      const turn = sequence;
      await loadIndex({force: true});
      if ((entry === qualifiedId || entry === id) && view.entryId === entry && turn === sequence && state.activeWorldId === worldId) {
        const result = await json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(qualifiedId)}`);
        if (result.ok && turn === sequence && view.entryId === entry && state.activeWorldId === worldId) {
          view.dossier = result.body;
          view.dossierWorld = state.activeWorldData;
          preview.dossiers.set(id, result.body);
          redrawInPlace();
          if (family && result.body.pages?.[0]) await loadPage(result.body.pages[0], turn);
        }
      }
      if (state.activeWorldId === worldId) await context.refreshWorldData?.();
      const name = !family && state.activeWorldId === worldId
        && view.index?.entries?.find(row => row.id === id || row.id === qualifiedId)?.name;
      if (name) announce('completed', t('Saved {name}', { name }), t('Undo canon edit takes it back.'));
    }

    /* The world calendar changed (web/world-calendar.js, FK-12): a dossier's
       Chronicle years are written in it on the server, so the open page and
       the hover cards are read again. Each answer is kept by the saved files,
       the calendar's among them, so clearing it gives back the first one. */
    async function rereadForCalendar() {
      const worldId = view.worldId;
      if (!worldId || worldId !== state.activeWorldId) return;
      preview.dossiers.clear();
      const entry = view.entryId;
      if (!entry || !view.dossier) return;
      const turn = sequence;
      const result = await json(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer/entry?id=${encodeURIComponent(entry)}`);
      if (!result.ok || !Array.isArray(result.body?.sections)) return;
      if (turn !== sequence || view.entryId !== entry || state.activeWorldId !== worldId) return;
      view.dossier = result.body;
      view.dossierWorld = state.activeWorldData;
      preview.dossiers.set(String(entry), result.body);
      redrawInPlace();
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(doc, 'click', event => {
        const button = event.target?.closest?.('[data-dossier-edit]');
        if (!button) return;
        const id = button.dataset.dossierEdit || doc.getElementById('le-realm-select')?.value;
        const from = view.dossier?.id === id
          ? { view: 'gazetteer', label: view.dossier.name || t('the Gazetteer') } : null;
        editPage(id, button.dataset.section, from);
      });
      listen(doc, 'cartovox:dossier-saved', event => refreshEditedPage(event).catch(error => announce('error', error.message)));
      listen(context.window || globalThis, 'cartovox:world-calendar-changed', () => { rereadForCalendar().catch(() => {}); });
      // A tag saved anywhere changes what the index carries; read it again.
      listen(doc, 'cartovox:tags-saved', event => {
        if (event.detail?.worldId && event.detail.worldId !== state.activeWorldId) return;
        view.index = null;
        view.indexWorld = null;
        loadIndex(true).then(() => { if (active()) render(); }).catch(() => {});
      });
      listen(elements.dossierContent, 'click', onClick);
      listen(elements.dossierContent, 'input', onInput);
      listen(elements.dossierContent, 'mouseover', onPreviewOver);
      listen(elements.dossierContent, 'mouseout', onPreviewOut);
      listen(elements.dossierContent, 'focusin', onPreviewOver);
      listen(elements.dossierContent, 'focusout', onPreviewOut);
      listen(elements.dossierContent, 'scroll', hidePreview);
      listen(elements.dossierContent, 'keydown', onPreviewKey);
      // The Compendium's page tools ask for a print (compendium-workspace.js).
      listen(doc, 'cartovox:compendium-print', () => { printView(); });
      return controller;
    }

    function dispose() {
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
      }
      hidePreview();
      preview.card?.remove?.();
      preview.card = null;
      initialized = false;
    }

    const controller = Object.freeze({
      init, dispose, render, open, show, editPage, showName, resolveName, prime, loadIndex, back, copyBrief, view,
      decoratePage, browseKind, openRandom, printArticle, printList, printKind, printView,
    });
    return controller;
  }

  return { create, renderers, addSectionEdits, searchWorld, gazetteerIdFor, onBody, figureUrl, loreFileUrl, tongueFigureUrl, sayInTongue, encodePath, revealScrollTop, scrollParent,
           revealNode, jumpToSection, GROUPS, STATUS_BADGES, alphabetical, sortKey, neighboursInKind, locatorPoint, homeMapPoint, homeRingPath,
           infoboxSection, worldMapUrl, PRINT_KIND_LIMIT };
}));
