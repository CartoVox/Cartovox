/* An area's position from reference places: calculated by the server,
   reviewed, and only then applied (brief-reviewed-change.js). Applied
   positions stay put when the references later move. */
(function attachAtlasBriefPositioning(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBriefPositioning = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function briefPositioningModule() {
    'use strict';

    const Reviewed = typeof module !== 'undefined' && module.exports
      ? require('./brief-reviewed-change.js') : globalThis.AtlasBriefReviewedChange;
    const FIELDS = ['mode', 'origin', 'target', 'distance', 'unit', 'bearing', 'fraction', 'preserve'];
    const copy = value => JSON.parse(JSON.stringify(value));
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (_match, name) => String(values[name]));

    function create(context = {}) {
      const esc = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, char =>
        ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[char])));
      const lifecycle = Reviewed.create({
        ...context,
        send: payload => context.fetch('/api/brief/placement', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
        failed: t('Could not calculate the position.'),
        stale: t('References or setup changed. Calculate again.'),
        initial: () => ({ mode: 'offset', origin: '', target: '', distance: '1000', unit: 'km', bearing: '90',
          fraction: '50', preserve: false }),
        capture,
        accept,
        sync,
      });

      /* Named areas, located realm homelands and this area's own centre,
         each by a key, so two places with one name stay apart. */
      function references(id) {
        const rows = [];
        const add = (key, label, point) => {
          const located = [point?.lat, point?.lon].every(value => typeof value === 'number' && Number.isFinite(value));
          if (located) rows.push({ key, label, lat: point.lat, lon: point.lon });
        };
        for (const [index, row] of (context.areas?.() || []).entries()) {
          if (row.id !== id && row.name?.trim()) {
            add(`area:${row.id}`, t('Area {number}: {name}', { number: index + 1, name: row.name }), row);
          }
        }
        for (const [index, row] of (context.homelands?.() || []).entries()) {
          if (row.name?.trim()) {
            add(`realm:${index}:${row.id || ''}`, t('Realm {number}: {name}', { number: index + 1, name: row.name }), row.homeland);
          }
        }
        add('current', t('This area’s current centre'), lifecycle.current(id)?.region);
        return rows;
      }

      function draft(id) {
        const row = lifecycle.draft(id);
        const refs = references(id);
        if (!row.origin && refs.length) row.origin = refs[0].key;
        if (!row.target) row.target = refs.find(ref => ref.key !== row.origin)?.key || '';
        return row;
      }

      function markup(region, open = false) {
        if (!['circle', 'rect'].includes(region.shape)) return '';
        const row = draft(region.id);
        const refs = references(region.id);
        const places = chosen => '<option value="" data-i18n="Choose a reference place">Choose a reference place</option>'
          + refs.map(ref => `<option value="${esc(ref.key)}" ${ref.key === chosen ? 'selected' : ''}>${esc(ref.label)}</option>`).join('');
        const option = (field, value, label, i18n = true) => `<option value="${value}" ${row[field] === value ? 'selected' : ''}${
          i18n ? ` data-i18n="${esc(label)}"` : ''}>${esc(label)}</option>`;
        const number = (field, label, value) => `<label><span data-i18n="${esc(label)}">${esc(label)}</span><input type="number" data-position-field="${field}" value="${esc(value)}" step="0.001"></label>`;
        return `<details class="thesis-place-position" data-depth="advanced" ${open ? 'open' : ''}><summary data-i18n="Position from reference places">Position from reference places</summary>
        <p class="side-note" data-i18n="Calculate a position, review its coordinates, then apply it. Applied positions stay fixed when reference places move.">Calculate a position, review its coordinates, then apply it. Applied positions stay fixed when reference places move.</p>
        <div class="thesis-place-fields">
          <label class="thesis-position-method"><span data-i18n="Position method">Position method</span><select data-position-field="mode">${
            option('mode', 'offset', 'Distance and bearing')}${option('mode', 'at', 'At a reference place')}${option('mode', 'between', 'Along a route')}</select></label>
          <label><span data-i18n="Reference place">Reference place</span><select data-position-field="origin">${places(row.origin)}</select></label>
          <label><span data-i18n="Second reference place">Second reference place</span><select data-position-field="target">${places(row.target)}</select></label>
          ${number('fraction', 'Way along route (%)', row.fraction)}
          ${number('distance', 'Distance', row.distance)}
          <label><span data-i18n="Distance unit">Distance unit</span><select data-position-field="unit">${
            option('unit', 'km', 'km', false)}${option('unit', 'miles', 'Miles')}</select></label>
          ${number('bearing', 'Bearing from north (°)', row.bearing)}
        </div>
        ${region.shape === 'rect' ? `<label class="thesis-position-preserve"><input type="checkbox" data-position-field="preserve" ${row.preserve ? 'checked' : ''}><span data-i18n="Keep rectangle dimensions in distance units">Keep rectangle dimensions in distance units</span></label><p class="side-note" data-i18n="Keep the current meridian height and centre-parallel width when moving. Longitude span may change with latitude. Calculate position reviews both coordinates and dimensions; pole crossings and size bounds still apply.">Keep the current meridian height and centre-parallel width when moving. Longitude span may change with latitude. Calculate position reviews both coordinates and dimensions; pole crossings and size bounds still apply.</p>` : ''}
        <div class="thesis-place-actions"><button type="button" class="btn btn-ghost btn-sm" data-position-calculate data-i18n="Calculate position">Calculate position</button><button type="button" class="btn btn-ghost btn-sm" data-position-apply data-i18n="Apply position">Apply position</button></div>
        <p class="side-note" data-i18n="Bearings run clockwise from north: 0° north, 90° east. Routes follow the shorter great-circle arc; 50% is halfway. Names may repeat in this picker because you choose an explicit reference.">Bearings run clockwise from north: 0° north, 90° east. Routes follow the shorter great-circle arc; 50% is halfway. Names may repeat in this picker because you choose an explicit reference.</p>
        <p class="thesis-position-status" data-position-status role="status"></p>
      </details>`;
      }

      /* Only the chosen method's values are sent; the server checks them. */
      function capture(id) {
        const row = draft(id);
        const refs = references(id);
        const origin = refs.find(ref => ref.key === row.origin);
        const target = refs.find(ref => ref.key === row.target);
        if (!origin || (row.mode === 'between' && !target)) throw new Error(t('Choose located reference places before calculating.'));
        const number = field => Reviewed.number(row[field], t('Enter a valid number in each active position field.'));
        const placement = { mode: row.mode, origin: { lat: origin.lat, lon: origin.lon } };
        if (row.mode === 'offset') Object.assign(placement, { distance: number('distance'), unit: row.unit, bearing: number('bearing') });
        if (row.mode === 'between') Object.assign(placement, { target: { lat: target.lat, lon: target.lon }, fraction: number('fraction') / 100 });
        const area = lifecycle.current(id)?.region;
        if (row.preserve && area?.shape === 'rect') Object.assign(placement, { preserve_distances: true, region: copy(area) });
        return { ...copy(context.inputs?.() || {}), placement };
      }

      /* The centre, and a kept rectangle's new spans, are what Apply writes. */
      function accept(answer, payload) {
        const failed = t('Could not calculate the position.');
        const result = { lat: Reviewed.finite(answer?.lat, failed), lon: Reviewed.finite(answer?.lon, failed) };
        if (payload.placement.preserve_distances) {
          result.lat_span_deg = Reviewed.finite(answer.sizes?.lat_span_deg, failed);
          result.lon_span_deg = Reviewed.finite(answer.sizes?.lon_span_deg, failed);
        }
        return result;
      }

      function sync(host) {
        for (const node of host?.querySelectorAll?.('[data-place-id]') || []) {
          const id = node.dataset.placeId;
          const row = draft(id);
          const panel = node.querySelector('.thesis-place-position');
          if (!panel) continue;
          const refs = references(id);
          const labels = new Map(refs.map(ref => [ref.key, ref.label]));
          for (const field of FIELDS) {
            const input = panel.querySelector(`[data-position-field="${field}"]`);
            if (!input) continue;
            input.disabled = field === 'origin' ? !refs.length
              : ['target', 'fraction'].includes(field) ? row.mode !== 'between'
                : ['distance', 'unit', 'bearing'].includes(field) ? row.mode !== 'offset' : false;
            if (['origin', 'target'].includes(field)) {
              for (const option of input.options || []) {
                const label = labels.get(option.value);
                if (label && option.textContent !== label) option.textContent = label;
              }
            }
          }
          const valid = lifecycle.ready(id);
          panel.querySelector('[data-position-apply]').disabled = !valid || row.busy;
          panel.querySelector('[data-position-calculate]').disabled = !context.fetch || !refs.length || row.busy;
          const message = row.result?.lat_span_deg != null
            ? t('Calculated position: {lat}°, {lon}°. Rectangle height: {height}°, width: {width}°. Apply position to accept.', {
              ...row.result, height: Number(row.result.lat_span_deg.toFixed(6)), width: Number(row.result.lon_span_deg.toFixed(6)) })
            : t('Calculated position: {lat}°, {lon}°. Apply position to move this area.', row.result || {});
          panel.querySelector('[data-position-status]').textContent = row.error || (valid ? message
            : row.applied ? t('Position applied.') : row.result ? t('References or setup changed. Calculate again.') : '');
        }
      }

      function change(event) {
        const field = event.target?.dataset?.positionField;
        if (!FIELDS.includes(field)) return false;
        const id = event.target.closest('[data-place-id]')?.dataset.placeId;
        if (lifecycle.current(id)) {
          lifecycle.edit(id, { [field]: field === 'preserve' ? event.target.checked : event.target.value });
        }
        return true;
      }

      return {
        markup, sync, change, references,
        click: event => lifecycle.click(event, { calculate: '[data-position-calculate]', apply: '[data-position-apply]' }),
        calculate: lifecycle.calculate,
        init: lifecycle.init,
        dispose: lifecycle.dispose,
      };
    }

    return { create };
  }));
