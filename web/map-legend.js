/* CartoVox map scale, property, class-filter, and static legend rendering. */
(function attachAtlasMapLegend(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapLegend = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function mapLegendModule() {
    'use strict';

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
        ['#4c453a', 'Hydrocarbons'], ['#6a5b48', 'Coal'],
        ['#a54837', 'Iron'], ['#7a2e3e', 'Banded iron formation'],
        ['#438f7d', 'Copper / base metals'],
        ['#cda741', 'Precious metals'], ['#dfcdaa', 'Salt / evaporites'],
        ['#755997', 'Strategic minerals'], ['#d2469d', 'Geothermal'],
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

    function create(context = {}) {
      const target = context.element || null;
      const units = context.units || {};
      const escape = context.escapeHtml || (value => String(value ?? ''));

      function scaleDisplay(scale) {
        const kind = units.kindForMetricUnit?.(scale?.unit);
        return {
          unit: kind ? units.unit?.(kind) : String(scale?.unit || ''),
          number(value, digits = 2) {
            return kind
              ? context.displayUnitNumber?.(kind, value, digits)
              : Number(value).toLocaleString(undefined, {
                maximumFractionDigits: digits,
              });
          },
          converted(value) {
            return kind ? units.convert?.(kind, value) : Number(value);
          },
        };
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
        target?.classList?.add('hidden');
        if (target) target.innerHTML = '';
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

      function render(view) {
        if (!target) return;
        if (view?.dynamic?.mode === 'variants') {
          const filter = context.dynamicMapFilter?.(view) || {};
          const variants = view.dynamic.variants || [];
          const parameters = view.dynamic.parameters || [];
          const active = variants.find(row => row.key === filter.variant)
            || variants[0];
          if (!active) {
            hide();
            return;
          }
          const display = scaleDisplay(active);
          const number = value => display.number(value, 2);
          const range = `${number(active.minimum)}–${number(active.maximum)}`;
          const gradient = `linear-gradient(90deg, ${
            (active.gradient || []).join(', ')})`;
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
            const prefix = metric.signed && value > 0 ? '+' : '';
            return `${prefix}${value.toLocaleString(undefined, {
              maximumFractionDigits: Math.abs(value) < 100 ? 1 : 0,
            })}`;
          };
          target.innerHTML = `
            <div class="map-property-head">
              <strong>Property</strong>
              <span>${escape(active.label)} · ${escape(range)} ${escape(display.unit)}</span>
            </div>
            <div class="map-property-controls">
              ${parameters.length ? `
                <div class="map-parameter-options" aria-label="Map calculation controls">
                  ${parameters.map(parameter => `
                    <label>
                      <span>${escape(parameter.label)}</span>
                      <select data-map-parameter="${escape(parameter.key)}"
                              aria-label="${escape(parameter.label)}">
                        ${parameterOptions(parameter, filter)}
                      </select>
                    </label>`).join('')}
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
                   aria-label="${escape(view.title)} property shown">
                ${variants.map(variant => `
                  <label class="map-filter-chip map-property-chip">
                    <input type="radio" name="map-property" data-map-variant="${escape(variant.key)}"
                           ${variant.key === active.key ? 'checked' : ''}>
                    <span>${escape(variant.label)}</span>
                  </label>`).join('')}
              </div>
            </div>
            <div class="map-property-scale" aria-label="${escape(active.label)} colour scale">
              <span>${number(active.minimum)}</span>
              <i style="--map-property-gradient:${escape(gradient)}"></i>
              <span>${number(active.maximum)} ${escape(display.unit)}</span>
            </div>`;
          target.classList.add('is-interactive', 'is-variant');
          target.classList.remove('hidden');
          return;
        }

        // Scalar and durable relief plates have no classes to toggle, but
        // their colours still need a measured, unit-aware scale.
        const continuousScale = view?.dynamic
          ? (view.dynamic.mode === 'scalar' ? view.dynamic.value_scale : null)
          : view?.value_scale;
        if (continuousScale) {
          const scale = continuousScale;
          const display = scaleDisplay(scale);
          // Significant digits keep a logarithmic low end from becoming zero.
          const number = (value) => {
            const amount = Number(display.converted(value));
            if (!Number.isFinite(amount)) return String(value);
            if (amount === 0) return '0';
            if (Math.abs(amount) < 1) {
              return amount.toPrecision(2).replace(/0+$/, '').replace(/\.$/, '');
            }
            return amount.toLocaleString(undefined, {
              maximumFractionDigits: Math.abs(amount) < 10 ? 1 : 0,
            });
          };
          const gradient = `linear-gradient(90deg, ${
            (scale.gradient || []).join(', ')})`;
          target.innerHTML = `
            <div class="map-property-head">
              <strong>Scale</strong>
              <span>${escape(scale.label)}${scale.log ? ' · logarithmic' : ''}</span>
            </div>
            <div class="map-property-scale" aria-label="${escape(scale.label)} colour scale">
              <span>${escape(number(scale.minimum))}</span>
              <i style="--map-property-gradient:${escape(gradient)}"></i>
              <span>${escape(number(scale.maximum))} ${escape(display.unit)}</span>
            </div>`;
          target.classList.add('is-interactive', 'is-variant');
          target.classList.remove('hidden');
          return;
        }

        if (view?.dynamic && view.dynamic.mode !== 'scalar') {
          const filter = context.dynamicMapFilter?.(view) || {
            selected: new Set(), overlays: {}, expanded: false,
          };
          const categories = view.dynamic.categories || [];
          const overlays = view.dynamic.overlays || [];
          const classesCollapsed = Boolean(context.mapClassesAreCollapsed?.());
          target.innerHTML = `
            <div class="map-filter-head">
              <div>
                <strong>Visible classes</strong>
                <span>${filter.selected.size} of ${categories.length} selected</span>
              </div>
              <div class="map-filter-actions">
                ${classesCollapsed ? '' : `
                  <button type="button" data-map-filter-action="all">All</button>
                  <button type="button" data-map-filter-action="none">None</button>
                  ${categories.length > 12 ? `
                    <button type="button" data-map-filter-action="expand"
                            aria-expanded="${filter.expanded}">
                      ${filter.expanded ? 'Less' : 'More'}
                    </button>` : ''}`}
                <button type="button" data-map-filter-action="collapse"
                        aria-controls="map-filter-class-options"
                        aria-expanded="${!classesCollapsed}">
                  ${classesCollapsed ? 'Show classes' : 'Hide classes'}
                </button>
              </div>
            </div>
            <div id="map-filter-class-options"
                 class="map-filter-options ${filter.expanded ? 'is-expanded' : ''} ${classesCollapsed ? 'is-collapsed' : ''}"
                 role="group" aria-label="Visible ${escape(view.title)} classes">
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
              <div class="map-filter-overlays" role="group" aria-label="Context overlays">
                <strong>Context</strong>
                ${overlays.map(overlay => `
                  <label>
                    <input type="checkbox" data-map-overlay="${escape(overlay.key)}"
                           ${filter.overlays[overlay.key] ? 'checked' : ''}>
                    <span>${escape(overlay.label)}</span>
                  </label>`).join('')}
              </div>` : ''}`;
          target.classList.add('is-interactive');
          target.classList.remove('is-variant');
          target.classList.remove('hidden');
          return;
        }

        target.classList.remove('is-interactive');
        target.classList.remove('is-variant');
        const legendKey = view?.legend || view?.id;
        const entries = legendKey === 'precipitation'
          ? precipitationEntries() : MAP_LAYER_LEGENDS[legendKey];
        if (!entries) {
          hide();
          return;
        }
        target.innerHTML = entries.map(([colour, label]) =>
          `<span><i style="--swatch:${colour}"></i>${escape(label)}</span>`
        ).join('');
        target.classList.remove('hidden');
      }

      return Object.freeze({
        render,
        scaleDisplay,
        precipitationEntries,
      });
    }

    return { create };
  }));
