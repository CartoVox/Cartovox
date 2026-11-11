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
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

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
  function figureUrl(worldId, path) {
    const clean = String(path || '').trim();
    if (!worldId || !(FIGURE_RE.test(clean) || ARMS_RE.test(clean))) return null;
    return `/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(String(path).trim())}`;
  }

  /* A tongue's script sheet or the tree of tongues (GET tongues/figure),
     drawn in the reader's language. */
  function tongueFigureUrl(worldId, kind, tongue) {
    if (!worldId || !tongue || !['script', 'tree'].includes(kind)) return null;
    const language = globalThis.AtlasInterfaceLanguage?.language?.() || 'en';
    return `/api/worlds/${encodeURIComponent(worldId)}/tongues/figure?tongue=${encodeURIComponent(tongue)}`
      + `&kind=${kind}&lang=${encodeURIComponent(language)}`;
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
        const score = scoreOf(name, String(entry.search || '').toLowerCase(), featureType,
          entry.feature_terms || []);
        if (score < 0) continue;
        rows.push({ score, rank: (GAZETTEER_RANK[entry.kind] ?? 5) * 10 + (entry.rank || 0), row: {
          title: entry.name, subtitle: entry.subtitle || '', label: entry.kind_label || '',
          gazetteerId: entry.id, path: entry.page || '',
        } });
      }
    }
    if (!group || group === 'pages') {
      for (const target of targets || []) {
        const title = String(target.title || '').toLowerCase();
        const phys = /\((phys_[0-9]+)\)$/.exec(title);
        if (seen.has(fold(title.replace(/\s*\(phys_[0-9]+\)$/, ''))) || (phys && seen.has(phys[1]))) continue;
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
  function gazetteerIdFor(gazetteer, title) {
    const wanted = String(title || '').split('|')[0].split('#')[0].trim().toLowerCase()
      .replace(/\.md$/, '').replace(/^.*\//, '');
    if (!wanted) return null;
    const phys = /\((phys_[0-9]+)\)$/.exec(wanted);
    const bare = wanted.replace(/\s*\(phys_[0-9]+\)$/, '');
    let best = null;
    let named = null;
    for (const entry of gazetteer?.entries || []) {
      if (phys && entry.id === `lands:${phys[1]}`) return entry.id;
      if (String(entry.name || '').toLowerCase() !== bare) {
        // A character's other names answer a link too, after every real name.
        if (!named && (entry.aliases || []).some(alias => String(alias).toLowerCase() === bare)) named = entry.id;
        continue;
      }
      const rank = GAZETTEER_RANK[entry.kind] ?? 5;
      if (!best || rank < best.rank) best = { rank, id: entry.id };
    }
    return best ? best.id : named;
  }


  /* HTML for a dossier and its surroundings. `escapeHtml` is the host's
     escaper; `figureSrc` maps a figure path to a URL or null. */
  function renderers({ escapeHtml, figureSrc = () => null, tongueFigureSrc = () => null,
                      canInsertFigure = false, openAll = false, canAddCharacter = false } = {}) {
    const esc = escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));

    function badgeHtml(status, statuses) {
      const word = STATUS_BADGES[status] && t(STATUS_BADGES[status]);
      if (!word) return '';
      const title = t(statuses?.[status] || '');
      return ` <span class="ms-badge ms-badge-${esc(status)}" title="${esc(title)}">${esc(word)}</span>`;
    }

    function factsHtml(facts, statuses) {
      if (!facts?.length) return '';
      return `<dl class="ms-facts">${facts.map(fact => `<div class="ms-fact"><dt>${esc(fact.label)}</dt><dd>${esc(fact.value)}${badgeHtml(fact.status, statuses)}${fact.note ? `<small>${esc(fact.note)}</small>` : ''}</dd></div>`).join('')}</dl>`;
    }

    function itemsHtml(items, statuses) {
      if (!items?.length) return '';
      return `<ul class="ms-items">${items.map(item => {
        if (typeof item === 'string') return `<li>${esc(item)}</li>`;
        return `<li class="ms-item ms-item-${esc(item.kind || 'note')}"><strong>${esc(item.title || '')}</strong>${badgeHtml(item.status, statuses)}${item.text ? `<span>${esc(item.text)}</span>` : ''}${item.question ? `<em>${esc(item.question)}</em>` : ''}${item.evidence ? `<small>${esc(item.evidence)}</small>` : ''}</li>`;
      }).join('')}</ul>`;
    }

    function sectionHtml(section, statuses, open) {
      if (!section) return '';
      const paragraphs = (section.paragraphs || []).map(text => `<p>${esc(text)}</p>`).join('');
      return `<details class="ms-section" data-ms-section="${esc(section.id)}"${open ? ' open' : ''}><summary>${esc(section.title)}${section.status ? badgeHtml(section.status, statuses) : ''}</summary>${paragraphs}${factsHtml(section.facts, statuses)}${itemsHtml(section.items, statuses)}</details>`;
    }

    function seasonsHtml(seasons) {
      if (!seasons?.length) return '';
      const rows = seasons.map(row => {
        const local = row.local_label && row.local_label !== String(row.label || '').toLowerCase()
          ? ` <small>${esc(row.local_label)}</small>` : '';
        const notes = (row.notes || []).length
          ? `<tr class="ms-season-notes"><td colspan="5">${esc(row.notes.join('; '))}</td></tr>` : '';
        return `<tr><th>${esc(row.label)}${local}</th><td>${row.temperature_c == null ? '—' : `${Math.round(row.temperature_c)} °C`}</td><td>${row.rain_mm == null ? '—' : `${row.rain_mm} mm`}</td><td>${row.daylight_hours == null ? '—' : `${row.daylight_hours} h`}</td><td>${esc(row.wind_from || '—')}</td></tr>${notes}`;
      }).join('');
      return `<details class="ms-section" data-ms-section="year" open><summary data-i18n="A year here">A year here</summary><table class="ms-seasons"><thead><tr><th>${esc(t('Season'))}</th><th>${esc(t('Temp'))}</th><th>${esc(t('Rain'))}</th><th>${esc(t('Daylight'))}</th><th>${esc(t('Wind'))}</th></tr></thead><tbody>${rows}</tbody></table><p class="ms-note" data-i18n="Season names follow the northern calendar; the small label is the local season. Daylight is the length of the day at the solstice or equinox that names the season.">Season names follow the northern calendar; the small label is the local season. Daylight is the length of the day at the solstice or equinox that names the season.</p></details>`;
    }

    function sensesHtml(senses) {
      const keys = ['sight', 'sound', 'smell', 'touch', 'living'].filter(key => senses?.[key]?.length);
      if (!keys.length) return '';
      const words = { sight: t('sight'), sound: t('sound'), smell: t('smell'), touch: t('touch'), living: t('living') };
      return `<details class="ms-section" data-ms-section="senses" open><summary>${esc(t('On the page'))} <span class="ms-badge ms-badge-prompt" data-i18n="prompt">prompt</span></summary><ul class="ms-senses">${keys.map(key => senses[key].map(text => `<li><b>${esc(words[key])}</b> ${esc(text)}</li>`).join('')).join('')}</ul></details>`;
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

    function lexiconHtml(lexicon) {
      if (!lexicon?.length) return '';
      return `<details class="ms-section" data-ms-section="lexicon"><summary>${esc(t('Lexicon'))} <small>${esc(t('{count} roots', { count: lexicon.length }))}</small></summary><p class="ms-lexicon">${lexicon.map(row => `<span><b>${esc(row.form)}</b> ${esc(row.meaning)}</span>`).join('')}</p><p class="ms-note" data-i18n="Roots seen in this tongue&#x27;s place names; join two for a new name.">Roots seen in this tongue's place names; join two for a new name.</p></details>`;
    }

    function figuresHtml(figures) {
      const rows = (figures || []).map(row => ({ ...row, src: figureSrc(row.path) })).filter(row => row.src);
      if (!rows.length) return '';
      return `<details class="ms-section" data-ms-section="figures" open><summary data-i18n="Figures">Figures</summary>${rows.map(row => `<figure class="ms-figure"><img src="${esc(row.src)}" alt="${esc(row.label)}" loading="lazy"><figcaption>${esc(row.label)}${row.kind === 'arms' && !row.insert_path ? '' : ` <button type="button" class="btn btn-ghost btn-sm" data-insert-figure="${esc(row.insert_path || row.path)}" data-caption="${esc(row.label)}"${canInsertFigure ? '' : ' disabled'} data-i18n="Insert figure">Insert figure</button>`}</figcaption></figure>`).join('')}</details>`;
    }

    /* A tongue's pictures: its script, folded away until wanted, and the
       family of tongues it belongs to. Each downloads as SVG for a handout. */
    function tongueFiguresHtml(rows) {
      const items = (rows || []).map(row => ({ ...row, src: tongueFigureSrc(row.kind, row.tongue) }))
        .filter(row => row.src);
      return items.map(row => `<details class="ms-section" data-ms-section="tongue-${esc(row.kind)}"${row.kind === 'tree' ? ' open' : ''}><summary>${esc(row.title)}</summary><figure class="ms-figure ms-tongue-figure"><img src="${esc(row.src)}" alt="${esc(row.title)}" loading="lazy"><figcaption>${esc(row.note || '')} <a class="btn btn-ghost btn-sm" href="${esc(row.src)}" download="${esc(row.file || 'tongue.svg')}" data-i18n="Download SVG">Download SVG</a></figcaption></figure></details>`).join('');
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
        married.set(edge.from, [...(married.get(edge.from) || []), edge.to]);
        married.set(edge.to, [...(married.get(edge.to) || []), edge.from]);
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
          for (const spouse of married.get(node.id) || []) {
            const other = inRow.find(item => item.id === spouse);
            if (other && !placed.has(other.id)) { placed.add(other.id); group.push('<span class="ms-family-wed" aria-label="married to" data-i18n-attrs="aria-label">⚭</span>', person(other)); }
          }
          parts.push(`<span class="ms-family-couple">${group.join('')}</span>`);
        }
        return `<div class="ms-family-row"><span class="ms-family-label">${esc(labels[String(level)] || '')}</span><div class="ms-family-people">${parts.join('')}</div></div>`;
      });
      return `<details class="ms-section" data-ms-section="family" open><summary data-i18n="Family tree">Family tree</summary><div class="ms-family">${rows.join('')}</div></details>`;
    }

    /* A tongue's given names for a character, each a page away. */
    function personNamesHtml(dossier) {
      const rows = dossier.person_names || [];
      if (!rows.length) return '';
      const tongue = dossier.tongue_label || dossier.name || '';
      return `<details class="ms-section" data-ms-section="person-names" open><summary>${esc(t('Names for a character'))} <small>${esc(t('in {tongue}', { tongue }))}</small></summary><ul class="ms-person-names">${rows.map(row => `<li><b>${esc(row.name)}</b> <small>${esc(row.say || '')}${row.meaning ? ` · “${esc(row.meaning)}”` : ''}</small>${canAddCharacter ? ` <button type="button" class="btn btn-ghost btn-sm" data-add-character="${esc(row.name)}" data-character-tongue="${esc(tongue)}" data-i18n="Add as character">Add as character</button>` : ''}</li>`).join('')}</ul><p class="ms-note">${esc(canAddCharacter ? t('Given names this tongue would give, from its own roots. Add one and it has a character page whose tongue is this one.') : t('Given names this tongue would give, from its own roots.'))}</p></details>`;
    }

    function pagesHtml(pages) {
      if (!pages?.length) return '';
      return `<details class="ms-section" data-ms-section="pages"><summary data-i18n="Pages">Pages</summary><div class="ms-chips">${pages.map(row => `<button type="button" class="ms-chip" data-open-page="${esc(row.path)}">${esc(row.title)}<small>${esc(t(row.label || 'Page'))}</small></button>`).join('')}</div></details>`;
    }

    /* The dossier as HTML. Sections come in the server's order; the year and
       the sensory prompts sit after the name, where a writer reaches first. */
    function dossierHtml(dossier) {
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
      const parts = [`<p class="ms-provenance-key">${key}</p>`];
      let placed = false;
      const place = () => {
        if (placed) return;
        placed = true;
        parts.push(seasonsHtml(dossier.seasons));
        parts.push(sensesHtml(dossier.senses));
      };
      for (const section of sections) {
        if (section.id === 'name') {
          parts.push(sectionHtml(section, statuses, true));
          place();
          continue;
        }
        if (section.id !== sections[0]?.id && !placed) place();
        parts.push(sectionHtml(section, statuses, openIds.has(section.id)));
      }
      place();
      parts.push(familyHtml(dossier.family_tree));
      parts.push(neighboursHtml(dossier.neighbours));
      parts.push(chipsSectionHtml('reach', t('Within reach'), dossier.landmarks, row => `${row.kind_label || ''} · ${row.distance_km} km ${row.bearing || ''}`, true));
      parts.push(chipsSectionHtml('connected', t('Connected'), dossier.related, row => row.relation || '', true));
      parts.push(lexiconHtml(dossier.lexicon));
      parts.push(personNamesHtml(dossier));
      parts.push(tongueFiguresHtml(dossier.tongue_figures));
      parts.push(figuresHtml(dossier.figures));
      parts.push(pagesHtml(dossier.pages));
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
      return `<nav class="ms-jump" aria-label="${esc(t('Sections of this entry'))}">${rows.map(row =>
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
        `<li><button type="button" class="manuscript-link-item" data-path="${esc(row.path || '')}" data-title="${esc(row.title)}"${row.gazetteerId ? ` data-gazetteer-id="${esc(row.gazetteerId)}"` : ''}>
          <span class="manuscript-link-title">${esc(row.title)}</span>
          <span class="manuscript-link-kind">${esc(t(row.label || ''))}</span>${row.subtitle ? `<span class="manuscript-link-sub">${esc(row.subtitle)}</span>` : ''}
        </button></li>`).join('');
    }

    function groupsHtml(active) {
      return GROUPS.map(([id, label]) =>
        `<button type="button" data-gazetteer-group="${esc(id)}" class="${id === active ? 'active' : ''}" aria-pressed="${id === active ? 'true' : 'false'}">${esc(t(label))}</button>`).join('');
    }

    function headerHtml(dossier) {
      dossier = sayAll(dossier);
      const say = dossier.pronunciation || {};
      const bits = [];
      if (dossier.subtitle) bits.push(dossier.subtitle);
      if (say.say) bits.push(say.gloss ? t('said {say}, “{gloss}”', { say: say.say, gloss: say.gloss }) : t('said {say}', { say: say.say }));
      const title = `<span class="manuscript-side-kind">${esc(dossier.kind_label || t('Entry'))}</span><h3>${esc(dossier.name)}</h3>${bits.length ? `<p class="manuscript-side-subtitle">${esc(bits.join(' · '))}</p>` : ''}`;
      /* A realm's arms stand beside its name, as a wiki's infobox shows a
         flag; the Figures section below keeps them to insert. */
      const arms = (dossier.figures || []).find(row => row.kind === 'arms');
      const src = arms ? figureSrc(arms.path) : null;
      if (!src) return title;
      return `<div class="ms-header-title"><div>${title}</div><img class="ms-header-arms" src="${esc(src)}" alt="${esc(arms.label)}"></div>`;
    }

    return { dossierHtml, quickStartHtml, resultsHtml, groupsHtml, headerHtml, badgeHtml };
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
  function stickyInset(box, view) {
    const top = box.getBoundingClientRect().top;
    let inset = 0;
    for (const child of box.children || []) {
      if (view.getComputedStyle(child).position !== 'sticky') continue;
      const rect = child.getBoundingClientRect();
      if (rect.top - top < 1) inset = Math.max(inset, rect.bottom - top);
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
  function revealNode(node, { focus = false, win = null } = {}) {
    const view = win || node?.ownerDocument?.defaultView || null;
    if (!node || !view) return;
    const box = scrollParent(node, view);
    if (box) {
      const boxRect = box.getBoundingClientRect();
      const inset = stickyInset(box, view);
      const top = revealScrollTop({
        scrollTop: box.scrollTop, boxTop: boxRect.top + inset, boxHeight: box.clientHeight - inset,
        targetTop: node.getBoundingClientRect().top,
      });
      if (top !== null) {
        const reduced = node.ownerDocument?.documentElement?.getAttribute?.('data-motion') === 'reduced'
          || Boolean(view.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
        if (typeof box.scrollTo === 'function') box.scrollTo({ top, behavior: reduced ? 'auto' : 'smooth' });
        else box.scrollTop = top;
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
    const ownedListeners = [];
    let initialized = false;
    let sequence = 0;
    let indexPromise = null;
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);

    const view = {
      worldId: null, index: null, indexWorld: null, query: '', group: '', sideQuery: '',
      entryId: null, dossier: null, page: null, loading: false, error: '',
    };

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

    function forWorld() {
      const worldId = state.activeWorldId || null;
      if (view.worldId !== worldId) {
        Object.assign(view, { worldId, index: null, indexWorld: null, query: '', group: '', sideQuery: '',
                              entryId: null, dossier: null, page: null, loading: false, error: '' });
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
        return view.index;
      })();
      try {
        return await indexPromise;
      } finally {
        indexPromise = null;
      }
    }

    /* The id a bare name answers to, from the loaded index; null until the
       index is in (callers may `prime()` it when a world opens). */
    function resolveName(title) {
      forWorld();
      return gazetteerIdFor(view.index, title);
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
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(page.path)}`);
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

    function showName(title) {
      const id = resolveName(title);
      if (id) return show(id);
      switchTab('dossier');
      selectView('gazetteer');
      view.query = String(title || '');
      view.entryId = null;
      view.dossier = null;
      render();
      return loadIndex().then(() => { render(); return null; });
    }

    function back() {
      const left = view.entryId;
      view.entryId = null;
      view.dossier = null;
      view.page = null;
      view.error = '';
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
        if (typeof copyText !== 'function') throw new Error('No clipboard');
        await copyText(dossier.brief_markdown);
        announce('completed', 'Brief copied', `${dossier.name} is on the clipboard as Markdown.`);
        return true;
      } catch (error) {
        announce('failed', 'Brief not copied', error.message || 'The clipboard is not available.');
        return false;
      }
    }

    function resultsRows() {
      const query = view.query.trim();
      return searchWorld(view.index, [], query, view.group === 'pages' ? '' : view.group, query ? 20 : 40);
    }

    function paint() {
      return renderers({
        escapeHtml, figureSrc: path => figureUrl(view.worldId, path), canInsertFigure: false, openAll: true,
        tongueFigureSrc: (kind, tongue) => tongueFigureUrl(view.worldId, kind, tongue),
        canAddCharacter: typeof request === 'function',
      });
    }

    function renderResults() {
      const target = doc.getElementById?.('gazetteer-results');
      if (!target) return;
      const draw = paint();
      if (!view.index) {
        target.innerHTML = '<li class="manuscript-link-empty">Reading the world…</li>';
        return;
      }
      // With a dossier open the index only returns when the author types.
      const query = view.query.trim();
      target.innerHTML = (view.dossier || view.loading) && !query && !view.group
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
      target.innerHTML = `<h4 class="gazetteer-page-title">${escapeHtml(page.title || 'From the vault')}</h4><div class="manuscript-side-body dossier-content" id="gazetteer-page-body"></div>`;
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
      if (actions) return actions.rowHtml(place, { worldId, omit: ['write'] });
      return `<div class="place-actions"><a class="btn btn-ghost btn-sm" href="/city-builder.html?${escapeHtml(new URLSearchParams({ world_id: worldId, place: String(dossier.id).replace(/^cities:/, '') }).toString())}" title="Open this place as a city at its true site, with its ground, rivers, roads, people and tongue; kept with the world" data-i18n="Open city" data-i18n-attrs="title">Open city</a></div>`;
    }

    /* A settlement whose city read its ground before the map was rebuilt, or
       before the town moved, offers to read it again; never done on its own
       (world/city_world.py refresh_ground). */
    function cityGroundHtml(dossier) {
      const ground = dossier.city?.ground;
      if (!ground?.stale) return '';
      return `<div class="place-actions gazetteer-city-ground" role="group" aria-label="${escapeHtml(t('City ground'))}">
        <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="city-ground" title="${escapeHtml(t('Read this city’s ground, rivers and coast from the map as it is now; its quarters and names stay'))}">${escapeHtml(t('Refresh ground from the map'))}</button>
        <span class="ms-note" role="status" data-gazetteer-city-ground-status></span></div>`;
    }

    async function refreshCityGround(button) {
      const worldId = forWorld();
      const city = view.dossier?.city;
      if (!worldId || !city) return;
      const line = host()?.querySelector?.('[data-gazetteer-city-ground-status]');
      button.disabled = true;
      if (line) line.textContent = t('Reading the ground at this place…');
      try {
        const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/city-ground`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ place_id: city.place_id, region: city.region_id || null }),
        });
        const body = await answer.json().catch(() => ({}));
        if (!answer.ok) throw new Error(body.error || t('The ground could not be read.'));
        open(view.entryId);
      } catch (error) {
        button.disabled = false;
        if (line) line.textContent = error.message;
      }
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
        if (sideQuery) { view.dossier = null; view.entryId = null; view.page = null; view.error = ''; }
      }
      const draw = paint();
      const dossier = view.dossier;
      const worldName = view.index?.world || '';
      const parts = [`<div class="gazetteer-view">
        <div class="gazetteer-head">
          <span class="eyebrow">Gazetteer${worldName ? ` · ${escapeHtml(worldName)}` : ''}</span>
          <input id="gazetteer-search" type="search" value="${escapeHtml(view.query)}" placeholder="Find a city, realm, river, range, sea, biome, tongue…" aria-label="Search the gazetteer" autocomplete="off" data-i18n-attrs="placeholder">
          <div class="manuscript-side-groups" id="gazetteer-groups" role="group" aria-label="Narrow the search" data-i18n-attrs="aria-label">${draw.groupsHtml(view.group)}</div>
          <ul id="gazetteer-results" class="manuscript-side-results"></ul>
        </div>`];
      if (view.loading) {
        parts.push('<p class="ms-note gazetteer-status" role="status" data-i18n="Reading the world…">Reading the world…</p>');
      } else if (view.error) {
        parts.push(`<p class="ms-note gazetteer-status" role="status">${escapeHtml(view.error)}</p>`);
      } else if (dossier) {
        parts.push(`<article class="gazetteer-article">
          <header>
            ${draw.headerHtml(dossier)}
            <div class="manuscript-side-page-actions">
              ${typeof openInManuscript === 'function' ? '<button type="button" class="btn btn-primary btn-sm" data-gazetteer-action="manuscript" title="Open this dossier beside the chapter you are writing" data-i18n="Write with it" data-i18n-attrs="title">Write with it</button>' : ''}
              ${dossier.edit && typeof editEntry === 'function' ? `<button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="edit" title="${escapeHtml(dossier.edit.lore_new ? 'Write lore that applies to the whole world' : dossier.edit.lore ? 'Change this entry’s category or what it applies to' : 'Change what the world wrote here, or write what it left blank; kept through regeneration')}">${dossier.edit.lore_new ? 'Write world lore' : 'Edit'}</button>` : ''}
              ${loreTarget(dossier) ? '<button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="write-lore" title="Start a page in Your lore that applies to this entry" data-i18n="Write lore about it" data-i18n-attrs="title">Write lore about it</button>' : ''}
              <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="copy" title="Copy the summary as Markdown" data-i18n="Copy summary" data-i18n-attrs="title">Copy summary</button>
              <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="map"${dossier.location && typeof focusMap === 'function' ? '' : ' disabled'} title="Show this place on the world map" data-i18n="Show on map" data-i18n-attrs="title">Show on map</button>
              ${/^continents:L\d+$/.test(view.entryId || '') ? `<button type="button" class="btn btn-ghost btn-sm" data-open-continent-map="${escapeHtml(view.entryId.slice(12))}" title="This continent as its own detailed map (Tools › Continents)" data-i18n="Open continent map" data-i18n-attrs="title">Open continent map</button>` : ''}
              ${dossier.child_map && typeof openChildMap === 'function' ? `<button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="child-map" title="A regional child map framed on ${escapeHtml(dossier.child_map.name)}, its borders drawn in">Open a child map of ${escapeHtml(dossier.child_map.name)}</button>` : ''}
              ${view.worldId ? `<a class="btn btn-ghost btn-sm" href="/scene-studio.html?world_id=${encodeURIComponent(view.worldId)}&amp;article_id=${encodeURIComponent(dossier.id)}" title="Scene maps whose link names this article" data-i18n="Linked scene maps" data-i18n-attrs="title">Linked scene maps</a>` : ''}
              ${dossier.location && !dossier.region_map && view.worldId && globalThis.AtlasPlaceClimate ? `<button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="climate-chart" title="${escapeHtml(t('This place’s months: temperature, rain, the dry season and its climate class'))}">${escapeHtml(t('Climate chart'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="almanac" title="${escapeHtml(t('This place’s year of sunrise and sunset, moons, eclipses and tides'))}">${escapeHtml(t('Almanac'))}</button>` : ''}
              <button type="button" class="btn btn-ghost btn-sm" data-gazetteer-action="back" data-i18n="Back to the index">Back to the index</button>
            </div>
            ${view.worldId && ['cities', 'regionplaces'].includes(dossier.kind) ? placeRowHtml(dossier, view.worldId) : ''}
            ${view.worldId ? cityGroundHtml(dossier) : ''}
          </header>
          <div class="manuscript-dossier">${draw.dossierHtml(dossier)}</div>
          <div id="gazetteer-page"></div>
        </article>`);
      } else if (!view.query.trim() && !view.group) {
        parts.push(`<div class="gazetteer-start">${draw.quickStartHtml(view.index)}</div>`);
      }
      parts.push('</div>');
      target.innerHTML = parts.join('');
      renderResults();
      renderPage();
      if (indexStale(worldId)) loadIndex().then(() => { if (active() && state.activeWorldId === worldId) render(); });
    }

    function onClick(event) {
      const target = host();
      if (jumpToSection(event, target)) return true;
      const entry = event.target?.closest?.('[data-gazetteer-id]');
      if (entry && target?.contains?.(entry)) {
        view.query = '';
        open(entry.dataset.gazetteerId);
        return true;
      }
      const group = event.target?.closest?.('[data-gazetteer-group]');
      if (group && target?.contains?.(group)) {
        view.group = String(group.dataset.gazetteerGroup || '');
        if (view.dossier) { view.dossier = null; view.entryId = null; view.page = null; render(); }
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
        addCharacter(character.dataset.addCharacter, character.dataset.characterTongue, character);
        return true;
      }
      const action = event.target?.closest?.('[data-gazetteer-action]');
      if (action && target?.contains?.(action)) {
        const kind = action.dataset.gazetteerAction;
        if (kind === 'copy') copyBrief();
        else if (kind === 'map' && view.dossier?.region_map && globalThis.AtlasContinentMaps?.instance) {
          showOnRegion(view.dossier);
        } else if (kind === 'map' && view.dossier?.location && typeof focusMap === 'function') {
          // A marker on the spot: a writer looking for "the highest peak"
          // should not have to find the middle of the screen.
          focusMap(view.dossier.location.lat, view.dossier.location.lon, {
            label: view.dossier.name || '', detail: view.dossier.subtitle || '',
            glyph: { 'extremes:highest': '▲', 'extremes:deepest': '▼' }[view.dossier.id] || '',
          });
        } else if (kind === 'child-map' && view.dossier?.child_map && typeof openChildMap === 'function') {
          openChildMap(view.dossier.child_map.region_id, view.dossier.child_map.name, action);
        } else if (kind === 'edit' && view.dossier?.edit && typeof editEntry === 'function') {
          editEntry(view.dossier.edit, view.dossier);
        } else if (kind === 'write-lore' && loreTarget(view.dossier)) {
          writeLore({ id: view.dossier.id, name: view.dossier.name || view.dossier.id });
        } else if (kind === 'manuscript' && view.dossier && typeof openInManuscript === 'function') {
          openInManuscript(view.dossier.id);
        } else if ((kind === 'climate-chart' || kind === 'almanac') && view.dossier?.location) {
          globalThis.AtlasPlaceClimate?.open({
            document: doc, fetch: request, worldId: view.worldId,
            lat: view.dossier.location.lat, lon: view.dossier.location.lon,
            name: view.dossier.name || '', units: globalThis.AtlasUnits?.current?.() || 'metric',
            view: kind === 'almanac' ? 'almanac' : 'chart',
          });
        } else if (kind === 'city-ground') {
          refreshCityGround(action);
        } else if (kind === 'back') back();
        return true;
      }
      return false;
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
      maps.openCard(String(dossier.id).split(':').slice(1).join(':'));
    }

    /* A name from a tongue's dossier becomes a character page (the book's
       own create_character), then its dossier opens. */
    async function addCharacter(name, tongue, button) {
      const worldId = forWorld();
      if (!worldId || !name) return;
      try {
        // The button says it is working; on success the dossier replaces it.
        const { response, body } = await trackWork(async () => {
          const answer = await request(`/api/worlds/${encodeURIComponent(worldId)}/manuscript`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'create_character', name, fields: tongue ? { tongue } : {} }),
          });
          return { response: answer, body: await answer.json().catch(() => ({})) };
        }, { control: button, working: 'Making the page…',
             notice: { title: `Still making a page for ${name}`,
                       detail: 'The character page is being written into the world\'s Compendium.' } });
        if (!response.ok || !body.character) throw new Error(body.error || 'The character page could not be made.');
        announce('completed', 'Character page made', `${body.character.name} now has a page under codex/characters, in ${tongue || 'this tongue'}.`);
        await loadIndex({ force: true });
        if (state.activeWorldId === worldId) await open(`characters:${body.character.id}`);
      } catch (error) {
        announce('failed', 'No character page made', error.message);
        if (button) button.disabled = false;
      }
    }

    function onInput(event) {
      const input = event.target;
      if (!input || input.id !== 'gazetteer-search') return;
      view.query = String(input.value || '');
      if (view.dossier || view.error) {
        // Typing again means looking for the next thing: keep the input and
        // its focus, and only swap the article for the results.
        const stale = view.dossier;
        view.dossier = null;
        view.entryId = null;
        view.page = null;
        view.error = '';
        if (stale) {
          const target = host();
          const article = target?.querySelector?.('.gazetteer-article');
          if (article) article.remove();
        }
      }
      renderResults();
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      listen(elements.dossierContent, 'click', onClick);
      listen(elements.dossierContent, 'input', onInput);
      return controller;
    }

    function dispose() {
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init, dispose, render, open, show, showName, resolveName, prime, loadIndex, back, copyBrief, view,
    });
    return controller;
  }

  return { create, renderers, searchWorld, gazetteerIdFor, figureUrl, tongueFigureUrl, encodePath, revealScrollTop, scrollParent,
           revealNode, jumpToSection, GROUPS, STATUS_BADGES };
}));
