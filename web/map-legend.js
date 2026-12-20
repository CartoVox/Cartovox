/* CartoVox map scale, property, class-filter, and static legend rendering. */
(function attachAtlasMapLegend(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapLegend = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapLegendModule() {
    'use strict';
    // A figure as the reader's language writes it (web/formatting.js): an
    // English interface keeps the device's own, as toLocaleString() wrote it.
    const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
      ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* A label the server wrote in English, in the reader's language: its
       message, or else each part of a "Cfa · Humid subtropical" label said
       on its own, so a code or a place's own name stays as it is. */
    function say(text) {
      if (typeof text !== 'string' || !text) return text;
      const said = t(text);
      return said === text && text.includes(' · ')
        ? text.split(' · ').map(part => t(part)).join(' · ') : said;
    }

    /* A data map as its key shows it: the title, properties, classes,
       overlays, choices and notes in the reader's language. Keys, units
       (said where they are shown, after the unit system reads them) and
       colours stay; a browsable picker says itself (localParameter). */
    function localView(view) {
      if (!view) return view;
      const named = row => (row && typeof row === 'object' ? {
        ...row,
        ...('label' in row ? { label: say(row.label) } : {}),
        ...(row.description ? { description: say(row.description) } : {}),
      } : row);
      const list = (rows, each) => (Array.isArray(rows) ? rows.map(each) : rows);
      // A scale's swatches say themselves (data-i18n, swatchRow).
      const scale = row => (row && typeof row === 'object' ? { ...row, label: say(row.label) } : row);
      const option = row => ({
        ...named(row),
        ...(row.group ? { group: say(row.group) } : {}),
        ...(typeof row.note === 'string' ? { note: say(row.note) } : {}),
        ...(row.metrics ? { metrics: list(row.metrics, named) } : {}),
      });
      const dynamic = view.dynamic && {
        ...view.dynamic,
        variants: list(view.dynamic.variants, row => ({ ...named(row), classes: list(row.classes, named) })),
        categories: list(view.dynamic.categories, named),
        overlays: list(view.dynamic.overlays, named),
        parameters: list(view.dynamic.parameters, parameter => (parameter.browse ? parameter
          : { ...parameter, label: say(parameter.label), options: list(parameter.options, option) })),
        colour_key: list(view.dynamic.colour_key, named),
        // A note joined from parts (the rock maps' source and count) is
        // said from the message saved beside it.
        reading_note: view.dynamic.i18n?.reading_note
          ? globalThis.AtlasInterfaceLanguage?.say?.(view.dynamic.i18n.reading_note, view.dynamic.reading_note)
            ?? view.dynamic.reading_note
          : say(view.dynamic.reading_note),
        value_scale: scale(view.dynamic.value_scale),
      };
      return { ...view, title: say(view.title), ...(view.value_scale ? { value_scale: scale(view.value_scale) } : {}),
        ...(view.dynamic ? { dynamic } : {}) };
    }

    const MAP_LAYER_LEGENDS = Object.freeze({
      soils: Object.freeze([
        ['#898480', 'Rocky'], ['#855c39', 'Brown forest'],
        ['#a79582', 'Podzol'], ['#433930', 'Black earth'],
        ['#ae4c30', 'Tropical leached'], ['#d3ad69', 'Arid mineral'],
        ['#675231', 'Alluvial'], ['#494340', 'Volcanic ash'],
        ['#444a34', 'Peat'], ['#b9c4c6', 'Permafrost'],
      ]),
      // Mirrors world/resources.py RESOURCES. The module contract fails if the
      // colours drift: a legend that disagrees with the map is worse than none.
      resources: Object.freeze([
        ['#40362a', 'Hydrocarbons'], ['#726450', 'Coal'],
        ['#a54837', 'Iron'], ['#7a2e3e', 'Banded iron formation'],
        ['#438f7d', 'Copper / base metals'],
        ['#cda741', 'Precious metals'], ['#dfcdaa', 'Salt / evaporites'],
        ['#6b4b8a', 'Strategic minerals'], ['#d2469d', 'Geothermal'],
        ['#b8d634', 'Uranium'], ['#6ec4de', 'Lithium'],
        ['#3654b2', 'Rare earths'], ['#e29678', 'Bauxite'],
        ['#588120', 'Phosphate'], ['#c8e8f4', 'Diamonds'],
        ['#e8781e', 'Offshore oil and gas'],
      ]),
    });

    const PRECIPITATION_LEGEND = Object.freeze([
      ['#eeeeee', 0, 24], ['#d1d1d1', 25, 74],
      ['#a6a8aa', 75, 124], ['#c97878', 125, 224],
      ['#d9a17d', 225, 274], ['#ffc66d', 275, 374],
      ['#fff36a', 375, 474], ['#9af39b', 475, 724],
      ['#32df43', 725, 974], ['#10b52d', 975, 1474],
      ['#087d2c', 1475, 2474], ['#08736a', 2475, 4974],
      ['#bc32ba', 4975, 7474], ['#74207c', 7475, 10004],
      ['#1775d1', 10005, null],
    ]);

    /* Lower case without accents or doubled spaces, as the searchable
       picker folds (select-picker.js), so "Açaí" answers "acai". */
    function foldText(text) {
      return String(text ?? '')
        .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .replace(/[_-]+/g, ' ')
        .toLowerCase().replace(/\s+/g, ' ').trim();
    }

    /* The options of a browsable parameter (the species picker) that answer
       a search and a group. Every word typed must appear in the option's
       name, id, group or uses, in any order, so "spice" finds cinnamon and
       saffron and "wine" finds the grape; the options keep their order. */
    function filterParameterOptions(options, { query = '', group = '' } = {}) {
      const words = foldText(query).split(' ').filter(Boolean);
      const wanted = String(group || '');
      return (options || []).filter(row => {
        if (wanted && String(row.group_key || row.group || '') !== wanted) return false;
        if (!words.length) return true;
        const haystack = foldText([
          row.label, row.english, row.key, row.group, ...(row.uses || []), ...(row.english_uses || []),
        ].join(' '));
        return words.every(word => haystack.includes(word));
      });
    }

    /* How many of the classes the key lists are on: a continent's own list
       may leave out classes the World map's state holds. */
    function shownSelected(view, filter) {
      return (view.dynamic.categories || []).filter(row => filter.selected.has(row.key)).length;
    }

    /* The attributes that identify a legend control across a re-render, so
       a keyboard user typing in the search or stepping through the groups
       keeps their place when the key is drawn again. */
    const FOCUS_ATTRIBUTES = Object.freeze([
      'data-map-parameter-search', 'data-map-parameter-group',
      'data-map-season', 'data-map-parameter', 'data-map-variant', 'data-map-class',
      'data-map-overlay', 'data-map-filter-action',
    ]);

    /* Beside a map's Colour gradient: the way to the author's own ramps
       (web/colour-ramp-studio.js), whose saved ramps join its choices. */
    function rampLink(parameter, escape, t) {
      if (parameter?.key !== 'palette') return '';
      return `<button type="button" class="text-btn map-ramp-link" data-colour-ramps-open
        data-tip="${escape(t('Make colour ramps of your own: they join these choices on this world’s maps.'))}">${escape(t('Edit colour ramps'))}</button>`;
    }

    function create(context = {}) {
      const target = context.element || null;
      const units = context.units || {};
      let categoryStructure = null;
      const escape = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));

      function paletteGradient(view,filter,fallback) {
        const option=view.dynamic?.parameters?.find(row=>row.key==='palette')?.options?.find(row=>row.key===filter.parameters?.palette);
        return option?.gradient?.length ? option.gradient : fallback;
      }
      function scaleDisplay(scale) {
        const kind = units.kindForMetricUnit?.(scale?.unit);
        return {
          unit: kind ? units.unit?.(kind) : say(String(scale?.unit || '')),
          number(value, digits = 2) {
            return kind
              ? context.displayUnitNumber?.(kind, value, digits)
              : deviceNumber(Number(value), {
                maximumFractionDigits: digits, signDisplay: 'negative',
              });
          },
          converted(value) {
            return kind ? units.convert?.(kind, value) : Number(value);
          },
        };
      }

      /* The histogram strip: how much of the map lies in each step of the
         ramp, drawn over the key's colour bar once the server has counted it
         (GET map-histogram, cells weighted by their area). A key drawn again
         for another view or property before the answer arrives keeps its
         plain bar. */
      const histograms = new Map();
      function histogramStrip(bins) {
        const top = Math.max(...bins, 1e-9);
        const bars = bins.map((share, index) => {
          const height = share > 0 ? Math.max(0.06, share / top) : 0;
          return `<rect x="${index + 0.08}" y="${(1 - height).toFixed(3)}" width="0.84" height="${height.toFixed(3)}"/>`;
        }).join('');
        return `<svg class="map-property-histogram" viewBox="0 0 ${bins.length} 1" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>`;
      }
      // A continuous key is useful even on a static relief sheet. Read
      // its distribution on demand, from the same field as the ramp.
      function explainScale(view) {
        const scale = target?.querySelector?.('.map-property-scale');
        const doc = target?.ownerDocument;
        if (!doc || !scale) return;
        scale.tabIndex = 0;
        scale.dataset.tip = t('Read the range, source and distribution of values.');
        scale.setAttribute('aria-label', t('Map layer legend'));
        scale.setAttribute('role','button');
        scale.setAttribute('aria-haspopup','dialog');
        const more = () => {
          const read = id => doc.getElementById(id)?.textContent.trim();
          const card = doc.createElement('div');
          card.popover = 'auto';
          card.className = 'scale-facts';
          card.setAttribute('role','dialog');
          card.setAttribute('aria-label', t('Map layer legend'));
          const source = read('active-map-evidence-class') || view.title;
          const confidence = read('active-map-evidence-limitation') || t('Not recorded');
          const range = [...scale.querySelectorAll('span')].map(n => n.textContent).join(' – ');
          card.innerHTML = `<strong>${escape(view.title)} · ${escape(range)}</strong>
            <p>${escape(t('Source'))} · ${escape(source)}</p>
            <p>${escape(t('Confidence'))} · ${escape(confidence)}</p>
            <strong>${escape(t('Distribution'))}</strong><div class="scale-bars"></div>
            <p class="scale-share"></p>`;
          const plot = card.querySelector('.scale-bars');
          const share = card.querySelector('.scale-share');
          const bar = scale.querySelector('i');
          const show = () => {
            if (bar?.firstElementChild) plot.replaceChildren(bar.firstElementChild.cloneNode(true));
            share.textContent = bar?.getAttribute('aria-label') || t('Not recorded');
          };
          show();
          const observer = new MutationObserver(show);
          if (bar) observer.observe(bar, {childList:true, attributes:true, attributeFilter:['aria-label']});
          if (view.id === 'relief' && context.worldId?.() && !bar?.dataset.histogram) {
            attachHistogram({id:view.id, dynamic:{endpoint:'/api/worlds/' +
              encodeURIComponent(context.worldId()) + '/dynamic-map'}}, {});
          }
          const close = doc.createElement('button');
          close.type = 'button';
          close.className = 'btn btn-ghost btn-sm';
          close.textContent = t('Close');
          close.onclick = () => card.hidePopover();
          card.append(close);
          card.addEventListener('toggle', () => {
            if (card.matches(':popover-open')) return;
            observer.disconnect();
            card.remove();
          });
          target.append(card);
          card.showPopover();
          close.focus({preventScroll:true});
        };
        scale.onclick = more;
        scale.onkeydown = event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            event.stopPropagation();
            more();
          }
        };
      }
      function attachHistogram(view, filter) {
        const endpoint = String(view?.dynamic?.endpoint || '').split('?')[0];
        if (!/\/dynamic-map$/.test(endpoint) || !globalThis.fetch) return;
        const query = new URLSearchParams({view: view.id, ...(filter?.parameters || {}),
          ...(filter?.variant ? {variant: filter.variant} : {})});
        query.delete('palette');
        const url = `${endpoint.replace(/dynamic-map$/, 'map-histogram')}?${query}`;
        if (!histograms.has(url)) {
          histograms.set(url, globalThis.fetch(url)
            .then(response => (response.ok ? response.json() : null)).catch(() => null));
        }
        const shown = target?.querySelector?.('.map-property-scale > i');
        if (shown) shown.dataset.histogram = url;
        histograms.get(url).then(result => {
          const bar = target?.querySelector?.('.map-property-scale > i');
          if (!result?.bins?.length || !bar || bar.dataset.histogram !== url) return;
          bar.innerHTML = histogramStrip(result.bins);
          bar.classList.add('has-histogram');
          bar.title = t('Bars: how much of the map lies in each step of the scale');
          // The bars said in words, for a reader who cannot see them.
          const total = result.bins.reduce((sum, share) => sum + share, 0) || 1;
          const most = result.bins.indexOf(Math.max(...result.bins));
          bar.setAttribute('role', 'img');
          bar.setAttribute('aria-label', t('How much of the map lies in each step of the scale: most in step {step} of {count}, {share}% of the map', {
            step: most + 1, count: result.bins.length, share: Math.round(result.bins[most] / total * 100) }));
        });
      }

      /* Colours a scale cannot hold, named beside it. One rides on the
         folded key's line; more (the Satellite look's ground covers) make
         the key a card, as a key with choices is, so none is cut off. */
      function swatchRow(swatches) {
        const row = swatches.map(swatch => {
          const pattern = swatch.dash;
          const stroke = Array.isArray(pattern) && pattern.length === 2 && pattern.every(Number.isFinite)
            ? `;--map-dash:${pattern[0]}px;--map-gap:${pattern[1]}px` : '';
          const icon = { 'capital-star': 'capital', 'port-anchor': 'port' }[swatch.symbol];
          const glyph = icon && globalThis.AtlasWorldExploration?.markerGlyph(icon);
          return `<span class="map-property-swatch">
              <i style="--map-property-swatch:${escape(swatch.colour)}${stroke}"${swatch.symbol
                ? ` data-map-symbol="${escape(swatch.symbol)}"` : ''} aria-hidden="true">${glyph
                ? `<svg viewBox="-7 -8 14 16" aria-hidden="true">${glyph}</svg>` : ''}</i>
              <span data-i18n="${escape(swatch.label)}">${escape(t(swatch.label))}</span>
            </span>`;
        }).join('');
        return swatches.length > 1 ? `<div class="map-property-controls map-property-swatches">${row}</div>` : row;
      }

      function precipitationEntries() {
        const digits = units.current?.() === 'imperial' ? 1 : 0;
        const suffix = units.unit?.('precipitation-mm') || 'mm';
        return PRECIPITATION_LEGEND.map(([colour, low, high]) => {
          const start = context.displayUnitNumber?.(
            'precipitation-mm', low, digits);
          const label = high == null
            ? `${start}+ ${suffix}`
            : `${start}–${context.displayUnitNumber?.(
              'precipitation-mm', high, digits)} ${suffix}`;
          return [colour, label];
        });
      }

      function hide() {
        target?.classList?.remove('is-browse');
        target?.classList?.add('hidden');
        if (target) target.innerHTML = '';
      }

      /* What a picker says beside itself (a history map's origins that are
         not offered, and why), in the reader's language from the message
         the server sent beside its English (world/ui_text.py). */
      function parameterNote(parameter) {
        return globalThis.AtlasInterfaceLanguage?.say(parameter.i18n?.note, parameter.note)
          ?? String(parameter.note || '');
      }

      /* A parameter's choices, in <optgroup>s when its options name a group
         (the species picker: crops, livestock, wild animals, wild plants). */
      function parameterOptions(parameter, filter) {
        const chosen = filter.parameters?.[parameter.key];
        const option = row => `
          <option value="${escape(row.key)}" ${row.key === chosen ? 'selected' : ''}>${
            escape(row.label)}</option>`;
        const rows = parameter.options || [];
        if (!rows.some(row => row.group)) return rows.map(option).join('');
        const groups = [];
        rows.forEach(row => {
          const name = String(row.group || 'Other');
          let group = groups.find(entry => entry.name === name);
          if (!group) { group = { name, rows: [] }; groups.push(group); }
          group.rows.push(row);
        });
        return groups.map(group => `<optgroup label="${escape(group.name)}">${
          group.rows.map(option).join('')}</optgroup>`).join('');
      }

      function focusMark() {
        const active = target?.ownerDocument?.activeElement;
        if (!active || active === target || !target.contains?.(active)) return null;
        const name = FOCUS_ATTRIBUTES.find(attribute => active.hasAttribute?.(attribute));
        if (!name) return null;
        return {
          name,
          value: active.getAttribute(name),
          radio: active.type === 'radio' ? active.value : null,
          start: typeof active.selectionStart === 'number' ? active.selectionStart : null,
          end: typeof active.selectionEnd === 'number' ? active.selectionEnd : null,
        };
      }

      function restoreFocus(mark) {
        if (!mark || !target?.querySelectorAll) return;
        const match = [...target.querySelectorAll(`[${mark.name}]`)].find(node =>
          node.getAttribute(mark.name) === mark.value
          && (mark.radio == null || node.value === mark.radio));
        if (!match) return;
        match.focus?.({ preventScroll: true });
        if (mark.start != null && typeof match.setSelectionRange === 'function') {
          try { match.setSelectionRange(mark.start, mark.end ?? mark.start); } catch (_error) { /* not a text field */ }
        }
      }

      /* A measured bound in the author's units: "16 to 25 degrees", "above 22 degrees",
         "below 1,800 m"; depth reads "0–40 m" or "deeper than 150 m". */
      function needText(row) {
        const kind = units.kindForMetricUnit?.(row.unit);
        const shown = value => (kind
          ? context.displayUnitNumber?.(kind, value, 0)
          : deviceNumber(Number(value), { maximumFractionDigits: 2, signDisplay: 'negative' }))
          ?? String(value);
        const suffix = kind ? (units.unit?.(kind) || row.unit) : (row.unit || '');
        const tail = suffix ? ` ${suffix}` : '';
        const low = row.low == null ? null : Number(row.low);
        const high = row.high == null ? null : Number(row.high);
        // "−12 to 8 degrees", not "-12–8 degrees", which reads as one number.
        if (low != null && high != null) {
          return low < 0 || high < 0
            ? t('{low} to {high}', { low: shown(low), high: shown(high) }) + tail
            : `${shown(low)}–${shown(high)}${tail}`;
        }
        const value = shown(low != null ? low : high) + tail;
        if (low != null) return row.key === 'depth' ? t('deeper than {value}', { value }) : t('above {value}', { value });
        if (high != null) return row.key === 'depth' ? t('shallower than {value}', { value }) : t('below {value}', { value });
        return t('any');
      }

      function browseGroups(parameter) {
        if (parameter.groups?.length) return parameter.groups;
        const groups = [];
        (parameter.options || []).forEach(row => {
          const key = String(row.group_key || row.group || '');
          if (!key) return;
          const known = groups.find(group => group.key === key);
          if (known) known.count += 1;
          else groups.push({ key, label: String(row.group || key), count: 1 });
        });
        return groups;
      }

      /* A browsable parameter (the species picker) in the reader's language.
         The server sends its names, groups, needs and key in English; a
         search still finds an option by its English name. */
      function localParameter(parameter) {
        const legend = Object.fromEntries(Object.entries(parameter.legend || {}).map(([domain, row]) => [domain, {
          ...row,
          stops: (row.stops || []).map(stop => ({ ...stop, label: say(stop.label) })),
          context: (row.context || []).map(item => ({ ...item, label: say(item.label) })),
        }]));
        return {
          ...parameter,
          english: parameter.label,
          label: say(parameter.label),
          groups: (parameter.groups || []).map(group => ({ ...group, label: say(group.label) })),
          legend,
          options: (parameter.options || []).map(row => ({
            ...row,
            english: row.label,
            label: row.author ? row.label : say(row.label),
            group: say(row.group),
            note: row.author ? row.note : say(row.note),
            english_uses: row.uses || [],
            uses: row.author ? (row.uses || []) : (row.uses || []).map(say),
            needs: (row.needs || []).map(need => ({ ...need, label: say(need.label) })),
            // A habit naming the world's realms comes with its message.
            habits: (row.habits || []).map((habit, index) => (row.i18n?.habits?.[index]
              ? globalThis.AtlasInterfaceLanguage?.say?.(row.i18n.habits[index], habit) ?? habit
              : say(habit))),
            metrics: (row.metrics || []).map(metric => ({ ...metric, label: say(metric.label), unit: say(metric.unit) })),
          })),
        };
      }

      /* The browser a parameter with many grouped options gets (the species
         picker): a search over names and uses, the groups as filter chips,
         the filtered picker itself, a card for the chosen option and a key
         saying what every colour on the map means. */
      function browseParameter(source, filter, view) {
        const parameter = localParameter(source);
        const key = String(parameter.key);
        const state = filter.browse?.[key] || {};
        const query = String(state.query || '');
        const group = String(state.group || '');
        const options = parameter.options || [];
        const chosenKey = filter.parameters?.[key] || parameter.default || options[0]?.key;
        const chosen = options.find(row => row.key === chosenKey) || options[0];
        const answered = filterParameterOptions(options, { query });
        const matches = filterParameterOptions(answered, { group });
        const groups = browseGroups(parameter);
        const collapsed = Boolean(context.mapClassesAreCollapsed?.());
        const noun = t(String(parameter.english || 'option').toLowerCase());
        const id = `map-browse-${escape(key)}`;
        const option = row => `
          <option value="${escape(row.key)}" ${row.key === chosen?.key ? 'selected' : ''}>${
            escape(row.label)}</option>`;
        const grouped = [];
        matches.forEach(row => {
          const name = String(row.group || t('Other'));
          let entry = grouped.find(item => item.name === name);
          if (!entry) { entry = { name, rows: [] }; grouped.push(entry); }
          entry.rows.push(row);
        });
        // The picker always holds what the map shows, even when the search
        // has moved on, so it never claims a species the map is not drawing.
        const shown = chosen && !matches.includes(chosen)
          ? `<optgroup label="${escape(t('On the map now'))}">${option(chosen)}</optgroup>` : '';
        const choices = shown + grouped.map(entry => `<optgroup label="${escape(entry.name)}">${
          entry.rows.map(option).join('')}</optgroup>`).join('');
        const first = matches[0];
        const missed = () => {
          if (query && group) return t('No {noun} matches “{query}” in this group', { noun, query });
          if (query) return t('No {noun} matches “{query}”', { noun, query });
          return group ? t('No {noun} matches in this group', { noun }) : t('No {noun} matches', { noun });
        };
        const count = query || group
          ? (matches.length
            ? t('{shown} of {count} {noun} match', { shown: matches.length, count: options.length, noun })
              + (first && first.key !== chosen?.key ? ` · ${t('Enter shows {name}', { name: first.label })}` : '')
            : missed())
          : t('{count} {noun} · type a name or a use (spice, wine, dye, wool)', { count: options.length, noun });
        const domain = chosen?.domain === 'sea' ? 'sea' : 'land';
        const variant = (view.dynamic?.variants || []).find(row => row.key === filter.variant)
          || view.dynamic?.variants?.[0];
        const comparing = key === 'species' && variant?.key !== 'suitability';
        const secondKey = filter.parameters?.compare_species || 'none';
        const second = options.find(row => row.key === secondKey);
        const mixed = comparing && second && second.domain !== chosen?.domain;
        const marineUnknown = comparing && domain === 'sea' && !mixed
          && view.dynamic?.comparison_contract?.marine_data_available === false;
        const legend = comparing ? {
          gradient: variant.gradient,
          stops: variant.key === 'difference' ? [
            {value: -1, color: '#40004b', label: t('−1: second species more suitable')},
            {value: 0, color: '#f7f7f7', label: t('0: equal suitability (including neither suitable)')},
            {value: 1, color: '#00441b', label: t('+1: first species more suitable')},
          ] : [
            {value: 0, color: '#919085', label: t('0: at least one cannot live here')},
            {value: 0.5, color: '#228343', label: t('0.5: both at least moderately suitable')},
            {value: 1, color: '#004529', label: t('1: both suitability indices are 1')},
          ],
          context: [{color: '#919085', label: mixed
            ? t('Land and sea habitats are incomparable: no cells coloured.')
            : marineUnknown ? t('Marine habitat data unavailable; blank cells are not zero suitability.')
            : domain === 'sea' ? t('Only shared sea habitat compared; the other domain keeps plain geography.')
              : t('Only shared land habitat compared; the other domain keeps plain geography.')}],
        } : parameter.legend?.[domain] || {};
        const stops = legend.stops || [];
        const gradient = `linear-gradient(90deg, ${(legend.gradient || []).join(', ')})`;
        const contextRows = legend.context || [];
        const shares = chosen?.metrics || [];
        return `
          <section class="map-browse" data-map-browse="${escape(key)}"
                   aria-label="${escape(t('Choose a {noun}', { noun }))}">
            <div class="map-browse-find">
              <label class="map-browse-search">
                <span data-i18n="Find">Find</span>
                <input type="search" id="${id}-search"
                       data-map-parameter-search="${escape(key)}"
                       value="${escape(query)}"
                       placeholder="Name or use (wine, dye…)"
                       data-first-match="${escape(first?.key || '')}"
                       aria-describedby="${id}-count"
                       autocomplete="off" spellcheck="false" data-i18n-attrs="placeholder">
              </label>
              <label class="map-browse-pick">
                <span>${escape(parameter.label)}</span>
                <select id="${id}-select" data-map-parameter="${escape(key)}"
                        aria-label="${escape(parameter.label)}">${choices}</select>
              </label>
            </div>
            <div class="map-browse-groups" role="radiogroup"
                 aria-label="${escape(t('{label} groups', { label: parameter.label }))}">
              ${[{ key: '', label: t('All'), count: answered.length }, ...groups.map(entry => ({
                ...entry,
                count: answered.filter(row =>
                  String(row.group_key || row.group || '') === entry.key).length,
              }))].map(entry => `
                <label class="map-filter-chip map-browse-group">
                  <input type="radio" name="map-browse-group-${escape(key)}"
                         data-map-parameter-group="${escape(key)}"
                         value="${escape(entry.key)}" ${entry.key === group ? 'checked' : ''}>
                  <span>${escape(entry.label)}</span>
                  <small>${escape(entry.count)}</small>
                </label>`).join('')}
            </div>
            <p class="map-browse-count" id="${id}-count" role="status" aria-live="polite">${
              escape(count)}</p>
            ${key === 'species' && parameter.ecosystem_mode && !view.continentKey ? `
              <div class="map-wildlife-actions">
                <button type="button" class="text-btn" data-wildlife-action="rules">${
                  escape(t('Ecosystem: {mode}', { mode: globalThis.AtlasAuthorSpecies?.modeLabel(parameter.ecosystem_mode) || '' }))}</button>
                <button type="button" class="text-btn" data-wildlife-action="add">${escape(t('Add species'))}</button>
                ${chosen ? `<button type="button" class="text-btn" data-wildlife-action="${chosen.author ? 'edit' : 'duplicate'}"
                  data-wildlife-species="${escape(chosen.key)}">${escape(chosen.author ? t('Edit species') : t('Duplicate species'))}</button>` : ''}
              </div>` : ''}
          </section>
          <section class="map-species-key" aria-label="What the colours mean" data-i18n-attrs="aria-label">
            <div class="map-species-key-head">
              <strong data-i18n="Key">Key</strong>
              <span>${escape(comparing ? say(variant.label) + ' · ' + say(variant.unit) : t('Habitat suitability, 0 to 1'))}</span>
              <button type="button" data-map-filter-action="collapse"
                      aria-expanded="${!collapsed}"
                      aria-label="${escape(collapsed ? t('Show what it needs and the plain colours') : t('Hide what it needs and the plain colours'))}">${
                        escape(collapsed ? t('More') : t('Less'))}</button>
            </div>
            ${comparing ? `<p class="map-species-note" role="status">${escape(mixed
              ? t('Land and sea habitats are incomparable: no cells coloured.')
              : marineUnknown ? t('Marine habitat data unavailable; blank cells are not zero suitability.')
              : t(domain === 'sea' ? '{first} compared with {second} · same sea habitat' : '{first} compared with {second} · same land habitat', {
                first: chosen?.label || t('First species'), second: second?.label || t('second species') }))}</p>` : ''}
            <i class="map-species-ramp" style="--map-property-gradient:${escape(gradient)}"></i>
            <ol class="map-species-stops">
              ${stops.map(stop => `
                <li><i style="--swatch:${escape(stop.color)}"></i><b>${escape(
                  deviceNumber(Number(stop.value), { maximumFractionDigits: 2, signDisplay: 'negative' }))}</b>${
                  escape(stop.label)}</li>`).join('')}
            </ol>
            ${collapsed ? '' : `
              <ul class="map-species-context">
                ${contextRows.map(row => `
                  <li><i style="--swatch:${escape(row.color)}"></i>${escape(row.label)}</li>`).join('')}
              </ul>`}
          </section>
          ${chosen ? `
            <section class="map-species-card" aria-label="${escape(t('About {name}', { name: chosen.label }))}">
              <div class="map-species-title">
                <strong>${escape(chosen.label)}</strong>
                <span>${escape(chosen.group || '')}${domain === 'sea' ? ` · ${escape(t('lives at sea'))}` : ''}</span>
              </div>
              ${chosen.broad_range ? `<p class="map-species-note">${escape(t('This species lives almost everywhere. Give it a more specific habitat.'))}</p>` : ''}
              ${chosen.note ? `<p class="map-species-note">${escape(chosen.note)}</p>` : ''}
              ${collapsed ? '' : `
                ${(chosen.needs || []).length ? `
                  <dl class="map-species-needs" aria-label="What it needs" data-i18n-attrs="aria-label">
                    ${chosen.needs.map(row => `
                      <div><dt>${escape(row.label)}</dt><dd>${escape(needText(row))}</dd></div>`).join('')}
                  </dl>` : ''}
                ${(chosen.habits || []).length ? `
                  <ul class="map-species-habits" aria-label="And also" data-i18n-attrs="aria-label">
                    ${chosen.habits.map(text => `<li>${escape(text)}</li>`).join('')}
                  </ul>` : ''}
                ${(chosen.uses || []).length ? `
                  <p class="map-species-uses"><b data-i18n="Uses">Uses</b> ${escape(chosen.uses.join(', '))}</p>` : ''}`}
              ${shares.length ? `
                <dl class="map-species-shares">
                  ${shares.map(metric => `
                    <div><dt>${escape(metric.label)}</dt><dd>${escape(deviceNumber(Number(metric.value), {
                      maximumFractionDigits: 1 }))} ${escape(metric.unit || '')}</dd></div>`).join('')}
                </dl>` : ''}
            </section>` : ''}`;
      }

      function render(view) {
        renderView(view);
        if (!target) return;
        const marks = view?.marks || [];
        const old = target.querySelector?.('[data-map-marks]');
        const key = JSON.stringify(marks);
        if (old?.dataset?.mapMarks === key) return;
        old?.remove();
        if (!marks.length) return;
        target.insertAdjacentHTML('beforeend', `<div data-map-marks="${escape(key)}">${swatchRow(marks)}</div>`);
        target.classList.remove('hidden');
      }

      function renderView(view) {
        if (view?.dynamic && !['scalar', 'variants', 'natural'].includes(view.dynamic.mode)) {
          const filter = context.dynamicMapFilter?.(view);
          const structure = JSON.stringify([view.id, view.title, view.dynamic,
            Boolean(filter?.expanded), Boolean(context.mapClassesAreCollapsed?.()), context.mapSeason?.(view)]);
          // A redraw can arrive while a label is being pressed. Keep its
          // input alive so the browser can finish that click's activation.
          if (filter && categoryStructure === structure
              && target?.querySelector?.('.map-filter-options')) {
            for (const input of target.querySelectorAll('[data-map-class]')) {
              input.checked = filter.selected.has(input.dataset.mapClass);
            }
            for (const input of target.querySelectorAll('[data-map-overlay]')) {
              input.checked = Boolean(filter.overlays[input.dataset.mapOverlay]);
            }
            const count = target.querySelector('[data-map-class-count]');
            if (count) count.textContent = t('{shown} of {count} selected', { shown: shownSelected(view, filter), count: (view.dynamic.categories || []).length });
            return;
          }
          categoryStructure = structure;
        } else categoryStructure = null;
        const mark = focusMark();
        const season = context.mapSeason?.(view);
        // Keep the existing season parameter as the single picker; only maps
        // without one need a shared control above their ordinary key.
        paint(view);
        if (view?.field_inset_km > 0 && target) {
          // A field set in from the belt's edges (world/ringworld.py airless):
          // every map says where the air stops and what lies beyond.
          const inset = units.format?.('distance-km', view.field_inset_km, { digits: 0 })
            || `${Math.round(view.field_inset_km)} km`;
          target.insertAdjacentHTML('beforeend', `<p class="map-reading-note" data-exposed-strip>${
            escape(t('Exposed to space beyond the field, {distance} from each edge: airless, frozen and bare.', { distance: inset }))}</p>`);
          target.classList.remove('hidden');
        } else if (view?.transparent_air_field && target) {
          target.insertAdjacentHTML('beforeend', `<p class="map-reading-note">${
            escape(t('A transparent field holds the air at both edges: walk to the rim and look out into space.'))}</p>`);
          target.classList.remove('hidden');
        }
        if (view?.spill_mountains && target) {
          target.insertAdjacentHTML('beforeend', `<p class="map-reading-note" data-spill-mountains>${
            escape(t('Spill mountains: sediment pumped from the seas and piled against the walls.'))}</p>`);
          target.classList.remove('hidden');
        }
        if (view?.id === 'biomes' && !view.continentKey && context.canMakeBiome?.()) {
          target?.insertAdjacentHTML('afterbegin', `<button type="button" class="text-btn" data-make-biome>${
            escape(t('Make your own biome'))}</button>`);
        }
        if (season && target) {
          const hasPicker = season.options.length && (view.dynamic?.parameters || []).some(row => row.key === 'season');
          const picker = !hasPicker && season.options.length ? `
            <label class="map-browse-pick"><span data-i18n="Season">Season</span>
              <select data-map-season aria-label="Season" data-i18n-attrs="aria-label">${season.options.map(row => `
                <option value="${escape(row.key)}" ${row.key === season.effective ? 'selected' : ''}>${escape(row.label)}</option>`).join('')}</select>
            </label>` : '';
          target.insertAdjacentHTML('afterbegin', `<div class="map-season-state">${picker}<p class="map-reading-note" data-map-season-note>${escape(season.note)}</p></div>`);
          target.classList.remove('hidden');
        }
        restoreFocus(mark);
      }

      function paint(source) {
        const view = localView(source);
        if (!target) return;
        // Only a class key folds to its swatch strip; any other key is whole.
        target.classList.remove('is-folded');
        if (view?.dynamic?.mode === 'natural') {
          const filter = context.dynamicMapFilter?.(view) || {};
          target.innerHTML = `
            <div class="map-property-head"><strong>${escape(view.title || t('Natural colour'))}</strong></div>
            ${(view.dynamic.parameters || []).map(parameter => `
              <label class="map-browse-pick"><span>${escape(parameter.label)}</span>
                <select data-map-parameter="${escape(parameter.key)}" aria-label="${escape(parameter.label)}">
                  ${(parameter.options || []).map(option => `<option value="${escape(option.key)}"
                    ${option.key === (filter.parameters?.[parameter.key] || parameter.default) ? 'selected' : ''}>${escape(option.label)}</option>`).join('')}
                </select></label>`).join('')}
            ${(view.dynamic.colour_key || []).map(swatch => `
              <span class="map-property-swatch">
                <i style="--map-property-swatch:${escape(swatch.colour)}" aria-hidden="true"></i>
                <span>${escape(swatch.label)}</span>
              </span>`).join('')}
            ${view.dynamic.reading_note ? `<p class="map-reading-note">${escape(view.dynamic.reading_note)}</p>` : ''}`;
          target.classList.remove('is-browse');
          target.classList.add('is-interactive', 'is-variant');
          target.classList.remove('hidden');
          return;
        }
        if (view?.dynamic?.mode === 'variants') {
          const filter = context.dynamicMapFilter?.(view) || {};
          const variants = view.dynamic.variants || [];
          const parameters = view.dynamic.parameters || [];
          const selectedVariant = variants.find(row => row.key === filter.variant) || variants[0];
          const active = selectedVariant && {...selectedVariant,
            gradient: paletteGradient(view,filter,selectedVariant.gradient)};
          if (!active) {
            hide();
            return;
          }
          const display = scaleDisplay(active);
          const number = value => display.number(value, 2);
          const range = `${number(active.minimum)}–${number(active.maximum)}`;
          const gradient = `linear-gradient(90deg, ${
            (active.gradient || []).join(', ')})`;
          const browsing = parameters.filter(parameter => parameter.browse);
          if (browsing.length) {
            // A browsable picker brings its own key; the generic ramp and a
            // one-choice property radio would only repeat it.
            target.innerHTML = `
              <div class="map-property-head">
                <strong>${escape(view.title || t('Map'))}</strong>
                <span>${escape(active.label)} · ${escape(active.unit || '')}</span>
              </div>
              ${browsing.map(parameter => browseParameter(parameter, filter, view)).join('')}
              ${parameters.filter(parameter => !parameter.browse).map(parameter => `
                <label class="map-browse-pick"><span>${escape(t(parameter.label))}</span>
                  <select data-map-parameter="${escape(parameter.key)}" aria-label="${escape(t(parameter.label))}">
                    ${(parameter.options || []).map(option => `<option value="${escape(option.key)}"
                      ${option.key === (filter.parameters?.[parameter.key] || parameter.default) ? 'selected' : ''}>${escape(t(option.label))}</option>`).join('')}
                  </select></label>${rampLink(parameter, escape, t)}`).join('')}
              ${view.id === 'species_ranges' ? '<p class="map-species-note" data-i18n="Compare habitat envelopes from the same saved world. Shared suitability is the lower of both values; difference is first minus second. Scores are indices, not area percentages. These are not observed distributions, history or counts. Land and sea habitats are incomparable; marine envelopes exclude lake surfaces. Wetland species use land-cell envelopes.">Compare habitat envelopes from the same saved world. Shared suitability is the lower of both values; difference is first minus second. Scores are indices, not area percentages. These are not observed distributions, history or counts. Land and sea habitats are incomparable; marine envelopes exclude lake surfaces. Wetland species use land-cell envelopes.</p>' : ''}
              ${variants.length > 1 ? `
                <div class="map-property-options" role="radiogroup"
                     aria-label="${escape(t('{title} property shown', { title: view.title }))}">
                  ${variants.map(variant => `
                    <label class="map-filter-chip map-property-chip"${variant.description ? ` title="${escape(variant.description)}"` : ''}>
                      <input type="radio" name="map-property" data-map-variant="${escape(variant.key)}"
                             ${view.id === 'species_ranges' && variant.key !== 'suitability' && (!filter.parameters?.compare_species || filter.parameters.compare_species === 'none') ? 'disabled' : ''}
                             ${variant.key === active.key ? 'checked' : ''}>
                      <span>${escape(variant.label)}</span>
                    </label>`).join('')}
                </div>` : ''}`;
            target.classList.add('is-interactive', 'is-variant', 'is-browse');
            target.classList.remove('hidden');
            return;
          }
          target.classList.remove('is-browse');
          const parameterEvidence = parameters.map(parameter => {
            const selected = (parameter.options || []).find(option =>
              option.key === filter.parameters?.[parameter.key])
              || parameter.options?.[0];
            return selected?.metrics?.length
              ? { parameter, selected }
              : null;
          }).filter(Boolean);
          const metricNumber = metric => {
            const value = Number(metric.value);
            if (!Number.isFinite(value)) return String(metric.value ?? '');
            // A signed change shows +, except one that rounds to nothing.
            return deviceNumber(value, {
              maximumFractionDigits: Math.abs(value) < 100 ? 1 : 0,
              signDisplay: metric.signed ? 'exceptZero' : 'negative',
            });
          };
          target.innerHTML = `
            <div class="map-property-head">
              <strong data-i18n="Property">Property</strong>
              <span>${escape(active.label)}${active.classes?.length ? '' : ` · ${escape(range)} ${escape(display.unit)}`}</span>
            </div>
            <div class="map-property-controls">
              ${parameters.length ? `
                <div class="map-parameter-options" aria-label="Map calculation controls" data-i18n-attrs="aria-label">
                  ${parameters.map(parameter => `
                    <label>
                      <span>${escape(parameter.label)}</span>
                      <select data-map-parameter="${escape(parameter.key)}"
                              aria-label="${escape(parameter.label)}">
                        ${parameterOptions(parameter, filter)}
                      </select>
                    </label>
                    ${parameter.note ? `<small class="map-parameter-note" data-map-parameter-note="${
                      escape(parameter.key)}">${escape(parameterNote(parameter))}</small>` : ''}`).join('')}
                </div>` : ''}
              ${parameterEvidence.map(({ parameter, selected }) => `
                <section class="map-scenario-evidence" aria-live="polite">
                  <div>
                    <strong>${escape(selected.label)}</strong>
                    <span>${escape(selected.note || parameter.note || '')}</span>
                  </div>
                  <dl>
                    ${selected.metrics.map(metric => `
                      <div>
                        <dt>${escape(metric.label)}</dt>
                        <dd>${escape(metricNumber(metric))} ${escape(metric.unit || '')}</dd>
                      </div>`).join('')}
                  </dl>
                </section>`).join('')}
              <div class="map-property-options" role="radiogroup"
                   aria-label="${escape(t('{title} property shown', { title: view.title }))}">
                ${variants.map(variant => `
                  <label class="map-filter-chip map-property-chip"${variant.description ? ` title="${escape(variant.description)}"` : ''}>
                    <input type="radio" name="map-property" data-map-variant="${escape(variant.key)}"
                           ${variant.key === active.key ? 'checked' : ''}>
                    <span>${escape(variant.label)}</span>
                  </label>`).join('')}
              </div>
            </div>
            ${active.classes?.length ? active.classes.map(row => `
              <span class="map-property-swatch">
                <i style="--map-property-swatch:${escape(row.color)}" aria-hidden="true"></i>
                <span>${escape(row.label)}</span>
              </span>`).join('') : `
            <div class="map-property-scale" aria-label="${escape(t('{label} colour scale', { label: active.label }))}">
              <span>${number(active.minimum)}</span>
              <i style="--map-property-gradient:${escape(gradient)}"></i>
              <span>${number(active.maximum)} ${escape(display.unit)}</span>
            </div>`}
            ${view.dynamic.reading_note ? `<p class="map-reading-note">${escape(view.dynamic.reading_note)}</p>` : ''}`;
          target.classList.add('is-interactive', 'is-variant');
          target.classList.remove('hidden');
          if (!active.classes?.length) attachHistogram(view, filter);
          explainScale(view);
          return;
        }

        // Scalar and durable relief plates have no classes to toggle, but
        // their colours still need a measured, unit-aware scale.
        target.classList.remove('is-browse');
        const continuousScale = view?.dynamic
          ? (view.dynamic.mode === 'scalar' ? view.dynamic.value_scale : null)
          : view?.value_scale;
        if (continuousScale) {
          const filter=context.dynamicMapFilter?.(view) || {};
          // The server names its scales in English (world/map_catalog.py).
          const scale = {...continuousScale,label:t(continuousScale.label || ''),
            gradient:paletteGradient(view,filter,continuousScale.gradient)};
          const display = scaleDisplay(scale);
          // Significant digits keep a logarithmic low end from becoming zero.
          const number = (value) => {
            const amount = Number(display.converted(value));
            if (!Number.isFinite(amount)) return String(value);
            if (amount === 0) return '0';
            if (Math.abs(amount) < 1) {
              const small = amount.toPrecision(2).replace(/0+$/, '').replace(/\.$/, '');
              return globalThis.AtlasFormatting?.localDecimal?.(small) ?? small;
            }
            return deviceNumber(amount, {
              maximumFractionDigits: Math.abs(amount) < 10 ? 1 : 0,
            });
          };
          const gradient = `linear-gradient(90deg, ${
            (scale.gradient || []).join(', ')})`;
          // A scale with a choice (the colour gradient) is a card, not the
          // folded one-line key: on that line the choice pushed the ramp
          // and its numbers out of sight.
          const choices = (view.dynamic?.parameters || []).map(parameter=>`<label class="map-property-parameter">${escape(parameter.label)}<select data-map-parameter="${escape(parameter.key)}">${parameter.options.map(option=>`<option value="${escape(option.key)}" ${option.key===(filter.parameters?.[parameter.key] || parameter.default)?'selected':''}>${escape(option.label)}</option>`).join('')}</select></label>${rampLink(parameter, escape, t)}`).join('');
          target.innerHTML = `
            <div class="map-property-head">
              <strong data-i18n="Scale">Scale</strong>
              <span>${escape(scale.label)}${scale.log ? ` · ${escape(t('logarithmic'))}` : ''}</span>
            </div>
            ${choices ? `<div class="map-property-controls">${choices}</div>` : ''}
            <div class="map-property-scale" aria-label="${escape(t('{label} colour scale', { label: scale.label }))}">
              <span>${escape(number(scale.minimum))}</span>
              <i style="--map-property-gradient:${escape(gradient)}"></i>
              <span>${escape(number(scale.maximum))} ${escape(display.unit)}</span>
            </div>${swatchRow(scale.swatches || [])}`;
          target.classList.add('is-interactive', 'is-variant');
          target.classList.remove('hidden');
          if (view.dynamic?.mode === 'scalar') attachHistogram(view, filter);
          explainScale(view);
          return;
        }

        target.classList.remove('is-browse');
        if (view?.dynamic && view.dynamic.mode !== 'scalar') {
          const filter = context.dynamicMapFilter?.(view) || {
            selected: new Set(), overlays: {}, expanded: false,
          };
          const categories = view.dynamic.categories || [];
          const overlays = view.dynamic.overlays || [];
          const classesCollapsed = Boolean(context.mapClassesAreCollapsed?.());
          target.innerHTML = `
            <div class="map-filter-head">
              ${(view.dynamic.parameters || []).map(parameter=>parameter.control==='range'
                ? `<label>${escape(parameter.label)}<input type="range" min="0" max="100" step="5" data-map-parameter="${escape(parameter.key)}" value="${escape(filter.parameters?.[parameter.key] || parameter.default)}"><output>${escape(filter.parameters?.[parameter.key] || parameter.default)}%</output></label>`
                : `<label>${escape(parameter.label)}<select data-map-parameter="${escape(parameter.key)}">${parameter.options.map(option=>`<option value="${escape(option.key)}" ${option.key===(filter.parameters?.[parameter.key] || parameter.default)?'selected':''}>${escape(option.label)}</option>`).join('')}</select></label>${rampLink(parameter, escape, t)}`).join('')}
              <div>
                <strong data-i18n="Visible classes">Visible classes</strong>
                <span data-map-class-count>${escape(t('{shown} of {count} selected', { shown: shownSelected(view, filter), count: categories.length }))}</span>
              </div>
              <div class="map-filter-actions">
                ${classesCollapsed ? '' : `
                  <button type="button" data-map-filter-action="all" data-i18n="All">All</button>
                  <button type="button" data-map-filter-action="none" data-i18n="None">None</button>
                  ${categories.length > 12 ? `
                    <button type="button" data-map-filter-action="expand"
                            aria-expanded="${filter.expanded}">
                      ${escape(filter.expanded ? t('Less') : t('More'))}
                    </button>` : ''}`}
                <button type="button" data-map-filter-action="collapse"
                        aria-controls="map-filter-class-options"
                        aria-expanded="${!classesCollapsed}">
                  ${escape(classesCollapsed ? t('Show classes') : t('Hide classes'))}
                </button>
              </div>
            </div>
            ${classesCollapsed ? `
              <div class="map-filter-strip" aria-hidden="true">${categories
                .filter(category => filter.selected.has(category.key))
                .map(category => `<i style="--swatch:${escape(category.color)}"></i>`).join('')}</div>` : ''}
            <div id="map-filter-class-options"
                 class="map-filter-options ${filter.expanded ? 'is-expanded' : ''} ${classesCollapsed ? 'is-collapsed' : ''}"
                 role="group" aria-label="${escape(t('Visible {title} classes', { title: view.title }))}">
              ${categories.map(category => `
                <label class="map-filter-chip" title="${escape(category.description || category.label)}">
                  <input type="checkbox" data-map-class="${escape(category.key)}"
                         ${filter.selected.has(category.key) ? 'checked' : ''}>
                  <i style="--swatch:${escape(category.color)}"></i>
                  <span>${escape(category.label)}</span>
                </label>`).join('')}
            </div>
            ${view.dynamic.reading_note ? `<p class="map-reading-note">${escape(view.dynamic.reading_note)}</p>` : ''}
            ${overlays.length ? `
              <div class="map-filter-overlays" role="group" aria-label="Context overlays" data-i18n-attrs="aria-label">
                <strong data-i18n="Context">Context</strong>
                ${overlays.map(overlay => `
                  <label>
                    <input type="checkbox" data-map-overlay="${escape(overlay.key)}"
                           ${filter.overlays[overlay.key] ? 'checked' : ''}>
                    <span>${escape(overlay.label)}</span>
                  </label>`).join('')}
              </div>` : ''}`;
          target.classList.add('is-interactive');
          if (classesCollapsed) target.classList.add('is-folded');
          target.classList.remove('is-variant');
          target.classList.remove('hidden');
          return;
        }

        target.classList.remove('is-interactive');
        target.classList.remove('is-variant');
        const legendKey = view?.legend || view?.id;
        // A continent's or region's own key brings its swatches with it.
        const entries = view?.entries || (legendKey === 'precipitation'
          ? precipitationEntries() : MAP_LAYER_LEGENDS[legendKey]);
        if (!entries) {
          hide();
          return;
        }
        target.innerHTML = entries.map(([colour, label]) =>
          `<span><i style="--swatch:${colour}"></i>${escape(say(label))}</span>`
        ).join('') + (legendKey === 'resources' ? depositsHint() : '');
        target.querySelector?.('[data-open-deposits]')?.addEventListener('click', () =>
          target.ownerDocument.getElementById('btn-deposits')?.click());
        target.classList.remove('hidden');
      }

      /* The prospectivity map paints provinces; the single named sites are
         the Deposits tool's. A Discord author found them only after asking
         ("I only see the classes"), so the key says where they are. */
      function depositsHint() {
        if (!target?.ownerDocument?.getElementById('btn-deposits')) return '';
        return `<p class="map-legend-deposits">${escape(t('These are provinces. Each named deposit, from tin and nickel to helium, is in Deposits.'))}
          <button type="button" class="text-btn" data-open-deposits>${escape(t('Open Deposits'))}</button></p>`;
      }

      return Object.freeze({
        render,
        scaleDisplay,
        precipitationEntries,
      });
    }

    return { create, filterParameterOptions, foldText, localView };
  }));
