/* CartoVox: a what-if prevailing wind on a region world (TP-7).

   A region world's winds are its host planet's. The Weather panel's
   "What-if wind" fold lets the author type another prevailing wind (a
   compass point such as SE, or a bearing such as 135, and a speed) and see
   the rain it would bring: POST …/region-world/wind {action: "preview"}
   solves the moisture again under it (world/whatif_wind.py) and answers
   with the region's rain now, under the what-if wind and the change, drawn
   in the map's own Rainfall colours. The preview is labelled as one and
   nothing is saved.

   Apply makes it the world's wind over the region: the world is rebuilt
   from its climate onward, keeping its terrain, and the region's map is
   built again on it, in the job dock like any rebuild. Undo puts back the
   wind it replaced the same way.

   Shown only on a region world's home map. Loads with the World workspace. */
(function attachAtlasRegionWind(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRegionWind = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regionWindModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const say = (message, english) => globalThis.AtlasInterfaceLanguage?.say?.(message, english)
    ?? String(english ?? '');
  const compassWord = value => globalThis.AtlasWeatherYear?.compassWord?.(value) ?? String(value ?? '');

  /* Rain in millimetres a year, as a reading. */
  function millimetres(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
    const Units = globalThis.AtlasUnits;
    return Units?.format ? Units.format('precipitation', Number(value), 0)
      : `${Math.round(Number(value))} mm`;
  }

  /* The facts a preview says, as [label, value] rows. Exported for tests. */
  function facts(preview) {
    const rain = preview?.rain_mm || {};
    const rows = [
      [t('Rain over the land now'), millimetres(rain.saved)],
      [t('Under the what-if wind'), millimetres(rain.what_if)],
    ];
    if (rain.what_if_windward !== null && rain.what_if_windward !== undefined) {
      rows.push([t('Slopes facing the wind'), `${millimetres(rain.saved_windward)} → ${millimetres(rain.what_if_windward)}`]);
      rows.push([t('Slopes in its lee'), `${millimetres(rain.saved_lee)} → ${millimetres(rain.what_if_lee)}`]);
    }
    rows.push([t('Land wetter · drier'), `${Math.round(100 * (preview?.land_share_wetter || 0))}% · `
      + `${Math.round(100 * (preview?.land_share_drier || 0))}%`]);
    return rows;
  }

  /* The wind a preview or the world holds, in words. */
  function windText(wind) {
    if (!wind) return t('The planet’s own winds');
    return t('From {compass} at {speed} m/s', { compass: compassWord(wind.compass), speed: wind.speed_ms });
  }

  function create({ doc = globalThis.document, win = globalThis.window } = {}) {
    const el = id => doc?.getElementById?.(id) || null;
    const bridge = () => win?.AtlasEditorBridge || {};
    let busy = false;
    let shown = null;      // the preview on screen: {worldId, data}
    let record = null;     // the region world's record: {worldId, data}

    function current() {
      const open = win?.AtlasContinentMaps?.instance?.current?.();
      // The map's public reading has no world id: the open world is the app's.
      const worldId = (globalThis.AtlasHelpers?.appState?.() || win?.state || {}).activeWorldId;
      return open && open.home && open.region && worldId ? { ...open, worldId } : null;
    }

    /* Whether the same region world is still open (current() is a fresh reading each call). */
    function still(open) {
      const now = current();
      return Boolean(now && open && now.worldId === open.worldId && now.region === open.region
        && now.level === open.level);
    }

    async function json(url, options) {
      const response = await win.fetch(url, options);
      let body = {};
      try { body = await response.json(); } catch (_) { body = {}; }
      return { ok: response.ok, body };
    }

    function post(worldId, body) {
      return json(`/api/worlds/${encodeURIComponent(worldId)}/region-world/wind`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    }

    function status(text) {
      const node = el('region-wind-status');
      if (node) node.textContent = text || '';
    }

    function sync() {
      const open = current();
      const section = el('region-wind');
      if (section) section.hidden = !open;
      const ready = Boolean(open && shown && shown.worldId === open.worldId);
      if (el('btn-region-wind-preview')) el('btn-region-wind-preview').disabled = busy || !open;
      if (el('btn-region-wind-apply')) el('btn-region-wind-apply').disabled = busy || !ready;
      const undo = el('btn-region-wind-undo');
      if (undo) undo.disabled = busy || !open || !(record && record.worldId === open?.worldId
        && Array.isArray(record.data?.wind_undo));
      const result = el('region-wind-result');
      if (result) result.hidden = !ready;
    }

    function weatherShown() {
      const panel = el('weather-year-panel');
      return Boolean(panel && !panel.classList?.contains('hidden'));
    }

    async function readRecord(open) {
      const { ok, body } = await json(`/api/worlds/${encodeURIComponent(open.worldId)}/region-world`);
      record = ok ? { worldId: open.worldId, data: body } : null;
      sync();
    }

    function render(data) {
      const pictures = data.pictures || {};
      for (const name of ['saved', 'what_if', 'change']) {
        const image = el(`region-wind-${name.replace('_', '-')}`);
        if (image) image.src = pictures[name] || '';
      }
      const title = el('region-wind-title');
      if (title) title.textContent = t('What-if: {wind}', { wind: windText(data.wind) });
      const list = el('region-wind-facts');
      if (list) {
        list.textContent = '';
        for (const [label, value] of facts(data)) {
          const row = doc.createElement('div');
          const term = doc.createElement('dt'); term.textContent = label;
          const detail = doc.createElement('dd'); detail.textContent = value;
          row.append(term, detail); list.appendChild(row);
        }
      }
      const present = el('region-wind-present');
      if (present) present.textContent = t('The world now: {wind}', { wind: windText(data.present_wind) });
    }

    async function preview() {
      const open = current();
      if (!open || busy) return;
      busy = true;
      shown = null;
      sync();
      status(t('Solving the moisture under this wind…'));
      try {
        const { ok, body } = await post(open.worldId, {
          action: 'preview', direction: el('region-wind-direction')?.value || '',
          speed: el('region-wind-speed')?.value || '' });
        if (!still(open)) return;
        if (!ok) { status(say(body.i18n?.error, body.error) || t('The what-if wind could not be solved.')); return; }
        shown = { worldId: open.worldId, data: body };
        render(body);
        status('');
      } finally {
        busy = false;
        sync();
      }
    }

    async function rebuild(open, body, title) {
      // The rebuild rewrites the inputs of the weather year this fold sits
      // in the moment it starts, and any frame of the old year still on its
      // way would then be refused. So the Weather tool shuts before anything
      // is asked (the confirmation's own redraw asks for none) and opens on
      // the new year when the rebuild ends, or at once if nothing starts.
      const reopen = Boolean(bridge().holdWeatherYear?.());
      const resume = () => { if (reopen && !weatherShown()) bridge().resumeWeatherYear?.(); };
      let launched = false;
      try {
        const plan = await post(open.worldId, body);
        if (!plan.ok) { status(say(plan.body.i18n?.error, plan.body.error)); return; }
        const label = say(plan.body.i18n?.label, plan.body.label);
        const estimate = say(plan.body.estimate?.i18n?.text, plan.body.estimate?.text || '');
        const description = [
          `${label}.`,
          plan.body.keeps_terrain
            ? t('The terrain stays exactly as it is. The climate is solved again with this wind over the region, then its rivers, lakes, life and towns, and the region’s map is built again on it. The world as it is now stays in its history as a restore point.')
            : t('The whole world is simulated again with this wind over the region, and the region’s map is built again on it. The world as it is now stays in its history as a restore point.'),
          estimate,
        ].filter(Boolean).join(' ');
        const answer = await bridge().requestConfirmation?.({
          eyebrow: t('What-if wind'), title, description, confirmLabel: t('Apply and rebuild') });
        if (!answer || !still(open)) return;
        const started = await post(open.worldId, { ...body, confirm: true });
        if (!started.ok) { status(say(started.body.i18n?.error, started.body.error)); return; }
        launched = true;
        status(t('Rebuilding: {label}.', { label }));
        shown = null;
        bridge().attachJob?.(open.worldId, {
          kind: 'climate', subtitle: t('What-if wind · rebuild'), startText: label,
          doneText: t('{label}. A restore point is in this world’s history.', { label }),
          onComplete: () => {
            resume();
            // The record says whether there is a wind to put back (Undo).
            void readRecord(open);
          },
          onFailure: resume,
        });
      } finally {
        if (!launched) resume();
      }
    }

    async function apply() {
      const open = current();
      if (!open || busy || !shown) return;
      busy = true;
      sync();
      try {
        const wind = shown.data.wind;
        await rebuild(open, { action: 'apply', direction: wind.from_deg, speed: wind.speed_ms },
          t('Make this the region’s wind and rebuild the world?'));
      } finally {
        busy = false;
        sync();
      }
    }

    async function undo() {
      const open = current();
      if (!open || busy) return;
      busy = true;
      sync();
      try {
        await rebuild(open, { action: 'undo' }, t('Put the region’s last wind back and rebuild the world?'));
      } finally {
        busy = false;
        sync();
      }
    }

    function wire() {
      el('btn-region-wind-preview')?.addEventListener('click', preview);
      el('btn-region-wind-apply')?.addEventListener('click', apply);
      el('btn-region-wind-undo')?.addEventListener('click', undo);
      el('region-wind-direction')?.addEventListener('keydown', event => {
        if (event.key === 'Enter') { event.preventDefault(); preview(); }
      });
      el('region-wind')?.addEventListener('toggle', () => {
        const open = current();
        if (open && el('region-wind').open) readRecord(open);
      });
      // The Weather panel draws whenever it is open: the fold follows the
      // map open beneath it.
      doc.addEventListener?.('cartovox:weather-year', () => {
        const open = current();
        if (shown && shown.worldId !== open?.worldId) shown = null;
        sync();
      });
      win?.addEventListener?.('cartovox:world-opened', () => {
        shown = null; record = null; sync();
        const open = current();
        if (open && el('region-wind')?.open) void readRecord(open);
      });
      sync();
    }

    return { wire, sync, preview, apply, undo };
  }

  let instance = null;
  function start() {
    if (instance || typeof document === 'undefined') return instance;
    instance = create();
    instance.wire();
    return instance;
  }
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
    else start();
  }

  return { create, facts, windText, start, get instance() { return instance; } };
}));
