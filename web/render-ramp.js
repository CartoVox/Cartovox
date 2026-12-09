/*
 * CartoVox Render Studio: colours by height.
 *
 * A composition may carry its own land and sea ramps -- a colour at each
 * height the author chooses -- in place of the palette's. `validate` applies
 * the rules `world.map_appearance.clean_custom_ramp` applies on the server:
 * 2-16 stops a ramp, heights strictly rising, land 0 to 9,000 m, sea -11,000
 * to 0 m, six-digit colours. The editor starts from the palette in use, so a
 * change begins from what the author was already looking at.
 */
(function attachRenderRamp(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderRamp = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function renderRampModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const LIMITS = Object.freeze({land: [0, 9000], sea: [-11000, 0]});
  const MAX = 16;
  const LABELS = {land: 'Land, by height above the sea', sea: 'Sea, by depth below it'};

  function validate(value) {
    if (value === null || value === undefined) return null;
    if (typeof value !== 'object' || Array.isArray(value)
      || Object.keys(value).sort().join() !== 'land,sea') throw new Error(t('Colours by height need a land ramp and a sea ramp.'));
    const out = {};
    for (const [key, [low, high]] of Object.entries(LIMITS)) {
      const stops = value[key];
      if (!Array.isArray(stops) || stops.length < 2 || stops.length > MAX) throw new Error(key === 'land' ? t('The land ramp needs 2 to {count} stops.', {count: MAX}) : t('The sea ramp needs 2 to {count} stops.', {count: MAX}));
      const clean = [];
      for (const stop of stops) {
        if (!Array.isArray(stop) || stop.length !== 2 || typeof stop[0] !== 'number' || !Number.isFinite(stop[0])
          || typeof stop[1] !== 'string' || !/^#[0-9a-f]{6}$/i.test(stop[1])) throw new Error(key === 'land' ? t('Each land stop is a height in metres and a six-digit colour.') : t('Each sea stop is a height in metres and a six-digit colour.'));
        if (stop[0] < low || stop[0] > high) throw new Error(key === 'land' ? t('Land stops lie between {low} and {high} m.', {low: deviceNumber(low), high: deviceNumber(high)}) : t('Sea stops lie between {low} and {high} m.', {low: deviceNumber(low), high: deviceNumber(high)}));
        if (clean.length && stop[0] <= clean[clean.length - 1][0]) throw new Error(key === 'land' ? t('Land stops must rise in height, each above the one before.') : t('Sea stops must rise in height, each above the one before.'));
        clean.push([stop[0], stop[1].toLowerCase()]);
      }
      out[key] = clean;
    }
    return out;
  }

  function fromStyle(style) {
    const ramp = style?.ramp;
    if (!ramp) return null;
    return validate({land: ramp.land.map(([h, c]) => [h, c]), sea: ramp.sea.map(([h, c]) => [h, c])});
  }

  /* A CSS gradient over the ramp's own height range, for the preview strip. */
  function gradient(stops) {
    const low = stops[0][0], high = stops[stops.length - 1][0], span = high - low || 1;
    return `linear-gradient(to right, ${stops.map(([h, c]) => `${c} ${((h - low) / span * 100).toFixed(1)}%`).join(', ')})`;
  }

  /* A new stop halfway up the widest gap, in the colour of the stop below. */
  function withStop(stops) {
    if (stops.length >= MAX) return stops;
    let at = 0;
    for (let i = 1; i < stops.length - 1; i++) if (stops[i + 1][0] - stops[i][0] > stops[at + 1][0] - stops[at][0]) at = i;
    const height = Math.round((stops[at][0] + stops[at + 1][0]) / 2);
    return [...stops.slice(0, at + 1), [height, stops[at][1]], ...stops.slice(at + 1)];
  }

  function create(context = {}) {
    const doc = context.document;
    const studio = context.studio;
    const node = id => doc.getElementById(id);
    const commit = context.commit || (() => {});
    const message = context.message || (() => {});
    const element = (tag, attributes = {}, text = '') => {
      const item = doc.createElement(tag);
      for (const [key, value] of Object.entries(attributes)) item.setAttribute(key, value);
      if (text) item.textContent = text;
      return item;
    };
    function palette() {
      const styles = studio.catalog?.map_styles || [];
      return styles.find(style => style.id === studio.appearance?.map_style) || styles.find(style => style.id === 'natural') || styles[0];
    }
    function apply(next, label) {
      try {
        const clean = validate(next);
        commit(label, clean);
      } catch (error) { message(error.message); render(); }
    }
    /* The world's own height ramps (colour-ramp-studio.js): one taken as
       this composition's, this composition's kept as one of them. */
    const library = () => globalThis.AtlasColourRampStudio?.instance || null;
    function libraryRow(ramp) {
      const shelf = library();
      if (!shelf) return null;
      const row = element('div', {class: 'render-ramp-library'});
      const kept = shelf.heightRamps();
      if (kept.length) {
        const pick = element('select', {'data-tip': 'Choose a saved elevation colour scale from this world.', 'data-ramp-library': '', 'aria-label': t('This world’s colour ramps')});
        kept.forEach((item, index) => pick.append(element('option', {value: String(index)}, item.name)));
        row.append(pick, element('button', {type: 'button', class: 'btn btn-ghost btn-sm', 'data-tip': 'Colour this composition with the selected elevation scale.', 'data-ramp-use': ''}, t('Use this ramp')));
      }
      if (ramp) row.append(element('button', {type: 'button', class: 'btn btn-ghost btn-sm', 'data-tip': 'Save this composition’s elevation scale for reuse in the world.', 'data-ramp-keep': ''}, t('Keep in this world’s ramps')));
      row.append(element('button', {type: 'button', class: 'text-btn', 'data-colour-ramps-open': ''}, t('Edit colour ramps')));
      return row;
    }
    let libraryAsked = false;
    function render() {
      const host = node('render-custom-ramp');
      if (!host || !studio.appearance) return;
      host.replaceChildren();
      const ramp = studio.appearance.custom_ramp;
      if (!libraryAsked && library()) {
        libraryAsked = true;
        library().load().then(() => render()).catch(() => {});
      }
      const shelf = libraryRow(ramp);
      if (!ramp) {
        host.append(element('p', {class: 'side-note'}, t('Using the {palette} colours. Edit them height by height to make this composition’s own.', {palette: palette()?.label || t('palette')})));
        const start = element('button', {type: 'button', class: 'btn btn-ghost btn-sm', 'data-ramp-start': '', 'data-tip': 'Start a custom elevation colour scale using the current palette.'}, t('Edit colours by height'));
        start.disabled = !palette()?.ramp;
        host.append(start);
        if (shelf) host.append(shelf);
        return;
      }
      for (const key of ['land', 'sea']) {
        const group = element('fieldset', {class: 'render-ramp', 'data-ramp': key});
        group.append(element('legend', {}, t(LABELS[key])));
        const strip = element('div', {class: 'render-ramp-strip', 'aria-hidden': 'true'});
        strip.style.background = gradient(ramp[key]);
        group.append(strip);
        ramp[key].forEach(([height, colour], index) => {
          const row = element('div', {class: 'render-ramp-row'});
          const heightInput = element('input', {type: 'number', step: '1', min: String(LIMITS[key][0]), max: String(LIMITS[key][1]),
            'data-tip': 'Choose the elevation at which this colour appears on the map.', 'data-ramp-height': `${key}:${index}`, 'aria-label': key === 'land' ? t('Land stop {number} height (m)', {number: index + 1}) : t('Sea stop {number} height (m)', {number: index + 1})});
          heightInput.value = String(height);
          const colourInput = element('input', {type: 'color', 'data-tip': 'Choose the colour drawn at this elevation.', 'data-ramp-colour': `${key}:${index}`,
            'aria-label': key === 'land' ? t('Land stop {number} colour', {number: index + 1}) : t('Sea stop {number} colour', {number: index + 1})});
          colourInput.value = colour;
          const remove = element('button', {type: 'button', class: 'text-btn', 'data-tip': 'Remove this elevation and its colour from the scale.', 'data-ramp-remove': `${key}:${index}`,
            'aria-label': key === 'land' ? t('Remove land stop {number}', {number: index + 1}) : t('Remove sea stop {number}', {number: index + 1})}, t('Remove'));
          remove.disabled = ramp[key].length <= 2;
          row.append(heightInput, element('span', {}, 'm'), colourInput, remove);
          group.append(row);
        });
        const add = element('button', {type: 'button', class: 'btn btn-ghost btn-sm', 'data-tip': 'Add another elevation and colour to this scale.', 'data-ramp-add': key}, t('Add a stop'));
        add.disabled = ramp[key].length >= MAX;
        group.append(add);
        host.append(group);
      }
      host.append(element('button', {type: 'button', class: 'btn btn-ghost btn-sm', 'data-tip': 'Replace this custom scale with the map palette’s elevation colours.', 'data-ramp-clear': ''}, t('Use the palette’s colours')));
      if (shelf) host.append(shelf);
    }
    function copy() {
      const ramp = studio.appearance.custom_ramp;
      return {land: ramp.land.map(stop => [...stop]), sea: ramp.sea.map(stop => [...stop])};
    }
    function onClick(event) {
      const target = event.target;
      if (target.closest('[data-ramp-start]')) { apply(fromStyle(palette()), 'edit colours by height'); return; }
      if (target.closest('[data-ramp-clear]')) { commit('use the palette colours', null); return; }
      if (target.closest('[data-ramp-use]')) {
        const chosen = library()?.heightRamps()[Number(node('render-custom-ramp')?.querySelector('[data-ramp-library]')?.value || 0)];
        if (chosen) apply(chosen.stops, 'use a world colour ramp');
        return;
      }
      if (target.closest('[data-ramp-keep]') && studio.appearance.custom_ramp) {
        library()?.keep({name: t('Colours by height'), kind: 'height', stops: copy()})
          .then(() => { message(t('Kept in this world’s colour ramps.')); render(); })
          .catch(error => message(error.message));
        return;
      }
      const add = target.closest('[data-ramp-add]');
      if (add) { const next = copy(); next[add.dataset.rampAdd] = withStop(next[add.dataset.rampAdd]); apply(next, 'add a colour stop'); return; }
      const remove = target.closest('[data-ramp-remove]');
      if (remove) {
        const [key, index] = remove.dataset.rampRemove.split(':');
        const next = copy(); next[key].splice(Number(index), 1); apply(next, 'remove a colour stop');
      }
    }
    function onChange(event) {
      const target = event.target;
      const field = target.dataset.rampHeight || target.dataset.rampColour;
      if (!field || !studio.appearance.custom_ramp) return;
      const [key, index] = field.split(':');
      const next = copy();
      if (target.dataset.rampHeight) next[key][Number(index)][0] = Number(target.value);
      else next[key][Number(index)][1] = target.value;
      apply(next, 'change a colour stop');
    }
    let attached = null;
    function init() {
      const host = node('render-custom-ramp');
      if (!host || attached === host) return;
      doc.addEventListener('cartovox:colour-ramps-changed', () => render());
      host.addEventListener('click', onClick);
      host.addEventListener('change', onChange);
      attached = host;
    }
    return {init, render};
  }

  return {LIMITS, MAX, validate, fromStyle, gradient, withStop, create};
}));
