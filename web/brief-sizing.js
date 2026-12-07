/* An area's size in distance units: calculated by the server, reviewed,
   and only then applied (brief-reviewed-change.js). Apply writes the
   dimensions alone; coordinates, words and effects stay as they were. */
(function attachAtlasBriefSizing(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBriefSizing = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function briefSizingModule() {
    'use strict';

    const Reviewed = typeof module !== 'undefined' && module.exports
      ? require('./brief-reviewed-change.js') : globalThis.AtlasBriefReviewedChange;
    const FIELDS = ['mode', 'measure', 'unit', 'distance', 'height', 'width', 'percent', 'area', 'areaUnit', 'aspect'];
    const SURFACE = ['area', 'areaUnit', 'aspect'];
    const copy = value => JSON.parse(JSON.stringify(value));
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (_match, name) => String(values[name]));

    function create(context = {}) {
      const esc = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, char =>
        ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' }[char])));
      const lifecycle = Reviewed.create({
        ...context,
        send: payload => context.fetch('/api/brief/sizing', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }),
        failed: t('Could not calculate the size.'),
        stale: t('Area or setup changed. Calculate size again.'),
        initial: id => ({ mode: 'set', measure: 'radius', unit: 'km',
          distance: String(lifecycle.current(id)?.region.radius_km || 500), height: '1000', width: '1000',
          percent: '100', area: '500000', areaUnit: 'km²', aspect: '1' }),
        capture,
        accept,
        sync,
      });
      const draft = id => lifecycle.draft(id);

      function markup(region, open = false) {
        if (!['circle', 'rect'].includes(region.shape)) return '';
        const row = draft(region.id);
        const circle = region.shape === 'circle';
        const input = (field, label, value) => `<label><span data-i18n="${esc(label)}">${esc(label)}</span><input type="number" data-sizing-field="${field}" value="${esc(value)}" step="0.001"></label>`;
        const option = (field, value, label, i18n = true) => `<option value="${value}" ${row[field] === value ? 'selected' : ''}${
          i18n ? ` data-i18n="${esc(label)}"` : ''}>${esc(label)}</option>`;
        return `<details class="thesis-place-sizing" data-depth="advanced" ${open ? 'open' : ''}><summary data-i18n="Size in distance units">Size in distance units</summary>
        <div class="thesis-place-fields">
          <label><span data-i18n="Sizing method">Sizing method</span><select data-sizing-field="mode">${
            option('mode', 'set', 'Set dimensions')}${option('mode', 'scale', 'Scale current area')}${option('mode', 'area', 'Set surface area')}</select></label>
          ${circle ? `<label><span data-i18n="Circle measurement">Circle measurement</span><select data-sizing-field="measure">${
            option('measure', 'radius', 'Radius')}${option('measure', 'diameter', 'Diameter')}</select></label>${
            input('distance', 'Requested circle distance', row.distance)}`
            : input('height', 'Requested height', row.height) + input('width', 'Requested width', row.width)}
          <label><span data-i18n="Size distance unit">Size distance unit</span><select data-sizing-field="unit">${
            option('unit', 'km', 'km', false)}${option('unit', 'miles', 'Miles')}</select></label>
          ${input('percent', 'Scale of current size (%)', row.percent)}
          ${input('area', 'Requested surface area', row.area)}
          <label><span data-i18n="Surface area unit">Surface area unit</span><select data-sizing-field="areaUnit">${
            option('areaUnit', 'km²', 'km²', false)}${option('areaUnit', 'mi²', 'Square miles')}${
            option('areaUnit', 'ha', 'Hectares')}${option('areaUnit', 'planet_percent', 'Share of planet (%)')}</select></label>
          ${circle ? '' : input('aspect', 'Rectangle width / height', row.aspect)}
        </div>
        <div class="thesis-place-actions"><button type="button" class="btn btn-ghost btn-sm" data-sizing-calculate data-i18n="Calculate size">Calculate size</button><button type="button" class="btn btn-ghost btn-sm" data-sizing-apply data-i18n="Apply size">Apply size</button></div>
        <p class="side-note" data-sizing-status role="status"></p>
        <p class="side-note" data-i18n="Calculate, review, then Apply size. Rectangle height follows a meridian; width follows the centre parallel on your planet. Scaling multiplies the current radius or both angular spans. Bounds and pole crossings are checked. Coordinates, descriptions, effects and ground controls stay as supplied.">Calculate, review, then Apply size. Rectangle height follows a meridian; width follows the centre parallel on your planet. Scaling multiplies the current radius or both angular spans. Bounds and pole crossings are checked. Coordinates, descriptions, effects and ground controls stay as supplied.</p>
        <p class="side-note" data-i18n="Surface area uses your configured sphere, including ocean inside the shape. Rectangle ratio is centre-parallel width divided by meridian height: 2 means twice as wide as tall. The actual land covered depends on generation and map resolution.">Surface area uses your configured sphere, including ocean inside the shape. Rectangle ratio is centre-parallel width divided by meridian height: 2 means twice as wide as tall. The actual land covered depends on generation and map resolution.</p>
      </details>`;
      }

      /* Only the active method's numbers are sent; the server checks them. */
      function capture(id) {
        const area = lifecycle.current(id)?.region;
        const row = draft(id);
        if (!area || !['circle', 'rect'].includes(area.shape)) throw new Error(t('Choose a circular or rectangular area.'));
        const number = field => Reviewed.number(row[field], t('Enter a number in each active size field.'));
        const sizing = { region: copy(area), mode: row.mode };
        if (row.mode === 'area') {
          Object.assign(sizing, { area: number('area'), area_unit: row.areaUnit });
          if (area.shape === 'rect') sizing.aspect_ratio = number('aspect');
        } else if (row.mode === 'scale') {
          sizing.percent = number('percent');
        } else {
          Object.assign(sizing, { unit: row.unit }, area.shape === 'circle'
            ? { measure: row.measure, distance: number('distance') }
            : { height: number('height'), width: number('width') });
        }
        return { ...copy(context.inputs?.() || {}), sizing };
      }

      /* The dimensions Apply may write, and the surface the area covers. */
      function accept(answer, payload) {
        const failed = t('Could not calculate the size.');
        const shape = payload.sizing.region.shape;
        if (answer?.shape !== shape) throw new Error(failed);
        const keys = shape === 'circle' ? ['radius_km'] : ['lat_span_deg', 'lon_span_deg'];
        const result = Object.fromEntries(keys.map(key => [key, Reviewed.finite(answer.sizes?.[key], failed)]));
        if (payload.sizing.mode === 'area') {
          result.summary = {
            area: Number(Reviewed.finite(answer.surface_area_km2, failed).toPrecision(8)),
            share: Number(Reviewed.finite(answer.planet_share_percent, failed).toPrecision(6)),
          };
        }
        return result;
      }

      function sync(host) {
        for (const node of host?.querySelectorAll?.('[data-place-id]') || []) {
          const id = node.dataset.placeId;
          const row = draft(id);
          const panel = node.querySelector('.thesis-place-sizing');
          if (!panel) continue;
          for (const field of FIELDS) {
            const input = panel.querySelector(`[data-sizing-field="${field}"]`);
            if (!input) continue;
            input.closest('label').hidden = SURFACE.includes(field) ? row.mode !== 'area'
              : field !== 'mode' && row.mode === 'area';
            input.disabled = row.busy || (field === 'mode' ? false : field === 'percent' ? row.mode !== 'scale'
              : SURFACE.includes(field) ? row.mode !== 'area' : row.mode !== 'set');
          }
          const valid = lifecycle.ready(id);
          panel.querySelector('[data-sizing-apply]').disabled = !valid || row.busy;
          panel.querySelector('[data-sizing-calculate]').disabled = !context.fetch || row.busy;
          const message = row.result?.radius_km != null
            ? t('Calculated radius: {radius} km. Apply size to accept.', { radius: Number(row.result.radius_km.toFixed(3)) })
            : t('Calculated height: {height}°, width: {width}°. Apply size to accept.', {
              height: Number(row.result?.lat_span_deg?.toFixed(6)), width: Number(row.result?.lon_span_deg?.toFixed(6)) });
          const summary = row.summary ? `${t('Surface area: {area} km² ({share}% of planet).', row.summary)} ` : '';
          panel.querySelector('[data-sizing-status]').textContent = row.error || (valid ? summary + message
            : row.applied ? t('Size applied.') : row.result ? t('Area or setup changed. Calculate size again.') : '');
        }
      }

      function change(event) {
        const field = event.target?.dataset?.sizingField;
        if (!FIELDS.includes(field)) return false;
        const id = event.target.closest('[data-place-id]')?.dataset.placeId;
        if (lifecycle.current(id)) lifecycle.edit(id, { [field]: event.target.value });
        return true;
      }

      return {
        markup, sync, change,
        click: event => lifecycle.click(event, { calculate: '[data-sizing-calculate]', apply: '[data-sizing-apply]' }),
        calculate: lifecycle.calculate,
        init: lifecycle.init,
        dispose: lifecycle.dispose,
      };
    }

    return { create };
  }));
