/* CartoVox Realms & settlements on a saved world: one control, every door.

   A tester wanted to "remove the pre-generated realms and make my own" and
   could not find where. The answer is two questions -- whose realms, and
   whose towns -- saved in the world's settings and applied by a rebuild that
   starts at the peoples (POST /api/worlds/{id}/civilisation), so the terrain
   the author is looking at does not move.

   It is asked where an author looks for it: a row on the world dashboard
   (the whole control), the Sculptor's Realm tool (clear or keep the
   generated realms before drawing), the Lore editor (a line and a way to
   the row) and the command palette. Every one of them is a host this module
   fills; none of them keeps a copy of the logic. */
(function attachAtlasRealmsControl(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRealmsControl = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function realmsControlModule() {
    'use strict';

    // Interface text in the reader's language (web/interface-language.js).
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* The words Create, Advanced settings and the command palette use
       (world/config.SETTING_CHOICES). "No realm borders" is the
       build_realms switch, folded in: it is a third answer to "which
       realms", not a separate question. */
    const REALMS = Object.freeze([
      Object.freeze({ value: 'generated', label: 'Generated realms' }),
      Object.freeze({ value: 'authored', label: 'Only the realms I draw' }),
      Object.freeze({ value: 'off', label: 'No realm borders' }),
    ]);
    const TOWNS = Object.freeze([
      Object.freeze({ value: 'full', label: 'Generated towns' }),
      Object.freeze({ value: 'authored', label: 'Only the places I place' }),
      Object.freeze({ value: 'none', label: 'No peoples — a physical world' }),
    ]);
    /* The towns answer as the world's line says it (a world without
       peoples has no towns line). */
    const TOWN_LINE_LABELS = Object.freeze({
      full: 'Towns: generated towns', authored: 'Towns: only the places i place',
    });
    /* Which roads: build_roads (the generated network) and drawn_roads (the
       Sculptor's Road tool) as one question (studio_routes/jobs.ROAD_LABELS).
       A world built without roads is "Only the roads I draw" with none drawn,
       and gets its roads back here or by drawing them. */
    const ROADS = Object.freeze([
      Object.freeze({ value: 'generated', label: 'Generated roads' }),
      Object.freeze({ value: 'authored', label: 'Only the roads I draw' }),
      Object.freeze({ value: 'none', label: 'No roads' }),
    ]);
    /* Which sea lanes, asked the same way: build_sea_lanes (lanes routed
       between the harbours) and drawn_sea_lanes (the lanes drawn with the
       Road tool or brought by an imported map) (studio_routes/jobs.LANE_LABELS). */
    const LANES = Object.freeze([
      Object.freeze({ value: 'generated', label: 'Sea lanes between ports', shortLabel: 'Between ports' }),
      Object.freeze({ value: 'authored', label: 'Only my sea lanes' }),
      Object.freeze({ value: 'none', label: 'No sea lanes' }),
    ]);

    function escape(value) {
      return String(value ?? '').replace(/[&<>"']/g, character => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
      })[character]);
    }

    /** Which of the three realm answers a saved setting is. */
    function realmsOf(setting) {
      if (!setting) return 'generated';
      if (setting.build_realms === false) return 'off';
      return setting.realm_source === 'authored' ? 'authored' : 'generated';
    }

    /** The saved settings a pair of answers stands for. */
    function settingsFor(realms, towns, current = {}) {
      return {
        civilisation: TOWNS.some(row => row.value === towns) ? towns : 'full',
        realm_source: realms === 'off'
          ? (current.realm_source || 'generated')
          : (realms === 'authored' ? 'authored' : 'generated'),
        build_realms: realms !== 'off',
      };
    }

    function realmCount(count) {
      return count === 1 ? t('1 realm') : t('{count} realms', { count });
    }

    /** Which of the three road answers a saved setting is. */
    function roadsOf(setting) {
      if (!setting) return 'generated';
      if (ROADS.some(row => row.value === setting.roads)) return setting.roads;
      if (setting.build_roads !== false) return 'generated';
      return setting.drawn_roads === false ? 'none' : 'authored';
    }

    /** Which of the three sea-lane answers a saved setting is. */
    function lanesOf(setting) {
      if (!setting) return 'generated';
      if (LANES.some(row => row.value === setting.sea_lanes)) return setting.sea_lanes;
      if (setting.build_sea_lanes !== false) return 'generated';
      return setting.drawn_sea_lanes === false ? 'none' : 'authored';
    }

    /** The request a road and sea-lane answer stands for. */
    function roadsRequest(roads, lanes) {
      return {
        roads: ROADS.some(row => row.value === roads) ? roads : 'generated',
        sea_lanes: LANES.some(row => row.value === lanes) ? lanes : 'generated',
      };
    }

    /** The author's own roads or sea lanes by who made them: "3 you drew ·
        12 from your map" (the Road tool and the blank canvas are drawn; an
        imported GeoJSON or Azgaar map is the author's map). */
    function ownRoutes(setting, kind) {
      const count = key => Math.max(0, Number(setting.counts?.[`${kind}_${key}`]) || 0);
      return [count('drawn') ? t('{count} you drew', { count: count('drawn') }) : '',
        count('imported') ? t('{count} from your map', { count: count('imported') }) : ''].filter(Boolean);
    }

    /** The world's roads in words:
        "Roads: generated · 3 you drew · 12 from your map · sea lanes between ports". */
    function roadsLine(setting) {
      if (!setting || setting.available === false) return '';
      const own = ownRoutes(setting, 'roads');
      const ownLanes = ownRoutes(setting, 'sea_lanes');
      const lanes = { generated: [t('sea lanes between ports'), ...ownLanes],
        authored: [t('only your own sea lanes'), ...(ownLanes.length ? ownLanes : [t('none yet')])],
        none: [t('no sea lanes')] }[lanesOf(setting)];
      const roads = { generated: [t('Roads: generated'), ...own],
        authored: [t('Roads: only your own'), ...(own.length ? own : [t('none drawn yet')])],
        none: [t('Roads: none')] }[roadsOf(setting)];
      // Railways are only ever the author's own (world/route_kinds.py).
      const rails = ['drawn', 'imported'].map(key => Math.max(0, Number(setting.counts?.[`railways_${key}`]) || 0));
      const railWords = [
        rails[0] ? (rails[0] === 1 ? t('1 railway you drew') : t('{count} railways you drew', { count: rails[0] })) : '',
        rails[1] ? (rails[1] === 1 ? t('1 railway from your map') : t('{count} railways from your map', { count: rails[1] })) : '',
      ].filter(Boolean);
      return [...roads, ...railWords, ...lanes].join(' · ');
    }

    /** The world's realms in words: "Generated realms · 9 realms". */
    function summary(setting, options = {}) {
      if (!setting || setting.available === false) return '';
      if (options.rebuilding) return t('Rebuilding the peoples…');
      if (setting.civilisation === 'none') return t('No realms · no peoples, a physical world');
      const count = Math.max(0, Number(setting.counts?.realms) || 0);
      const realms = realmsOf(setting);
      if (realms === 'off') return t('No realms · realm borders are off');
      if (realms === 'authored') {
        return count ? t('Only the realms you draw · {realms}', { realms: realmCount(count) })
          : t('Only the realms you draw · none drawn yet');
      }
      return count ? t('Generated realms · {realms}', { realms: realmCount(count) }) : t('No realms');
    }

    function townsLine(setting) {
      if (!setting || setting.available === false || setting.civilisation === 'none') return '';
      const row = TOWNS.find(item => item.value === setting.civilisation) || TOWNS[0];
      return t(TOWN_LINE_LABELS[row.value]);
    }

    function costText(price) {
      if (!price) return '';
      const seconds = Number(price.seconds);
      const about = Number.isFinite(seconds) && seconds > 0
        ? (seconds >= 90 ? t('about {minutes} min', { minutes: Math.round(seconds / 60) })
          : t('about {seconds} s', { seconds })) : '';
      const reason = price.reason || t('it was not kept');
      if (price.starts_at === 'peoples') {
        return about ? t('Rebuilds from the peoples onward, {about}. Terrain, climate and rivers stay identical.', { about })
          : t('Rebuilds from the peoples onward. Terrain, climate and rivers stay identical.');
      }
      return about
        ? t('This world has no saved ground to start from ({reason}), so the rebuild simulates the whole world, {about}. Terrain comes out the same.', { reason, about })
        : t('This world has no saved ground to start from ({reason}), so the rebuild simulates the whole world. Terrain comes out the same.', { reason });
    }

    function options(rows, selected, compact = false) {
      return rows.map(row => {
        const short = compact && row.shortLabel;
        const title = short ? ` title="${escape(t(row.label))}"` : '';
        return `<option value="${escape(row.value)}"${row.value === selected ? ' selected' : ''}${title}>${escape(t(short || row.label))}</option>`;
      }).join('');
    }

    function create(context = {}) {
      const doc = context.document || globalThis.document || {};
      const request = context.fetch || ((...args) => globalThis.fetch(...args));
      const worldId = context.worldId || (() => null);
      const worldSetting = context.worldSetting || (() => null);
      const followJob = context.followJob || (() => {});
      const announce = context.announce || (() => {});
      const reveal = context.reveal || (() => {});
      const hierarchyButton = () => context.openDivisions
        ? '<button type="button" class="btn btn-ghost btn-sm" data-tip="Open the political hierarchy to inspect realms and their subdivisions." data-realms-action="divisions" data-i18n="Political hierarchy">Political hierarchy</button>' : '';
      /* Every nation in one list (nations.js): the first door an author
         who wants to change a nation needs, so it leads each variant. */
      const nationsButton = () => context.openNations
        ? '<button type="button" class="btn btn-primary btn-sm" data-realms-action="nations" title="Rename, recolour, add, remove, merge and paint the ground of every nation" data-i18n="Edit nations" data-i18n-attrs="title">Edit nations</button>' : '';
      const state = {
        world: null, applied: null, draft: null, price: null, priceKey: '',
        pending: false, open: false, status: '', statusWorld: null,
      };
      let initialized = false;
      let priceVersion = 0;

      /* The world's setting as saved, or as just asked for while the rebuild
         that applies it is still running. */
      function current() {
        const id = worldId();
        const saved = worldSetting();
        if (!id || !saved || saved.available === false) return null;
        const applied = state.applied;
        if (applied && applied.world === id) {
          /* The config is written when the rebuild commits, with the world
             it describes, so the saved setting agreeing is the rebuild done. */
          const done = ['civilisation', 'realm_source', 'build_realms']
            .every(key => saved[key] === applied.setting[key])
            && (applied.setting.roads === undefined || roadsOf(saved) === applied.setting.roads)
            && (applied.setting.sea_lanes === undefined
              || lanesOf(saved) === applied.setting.sea_lanes);
          if (!done) return { ...saved, ...applied.setting, counts: saved.counts, rebuilding: true };
          state.applied = null;
        }
        return saved;
      }

      function syncWorld() {
        const id = worldId();
        if (state.world === id) return;
        state.world = id;
        state.draft = null;
        state.price = null;
        state.priceKey = '';
        state.open = false;
        if (state.statusWorld !== id) state.status = '';
      }

      function draft(setting) {
        if (!state.draft) {
          state.draft = { realms: realmsOf(setting), towns: setting?.civilisation || 'full',
            roads: roadsOf(setting), lanes: lanesOf(setting) };
        }
        return state.draft;
      }

      /* The whole request the form stands for: realms, towns, roads, lanes. */
      function wantedBody(setting) {
        const choice = draft(setting);
        return { ...settingsFor(choice.realms, choice.towns, setting),
          ...roadsRequest(choice.roads, choice.lanes) };
      }

      function changed(setting) {
        if (!setting) return false;
        const wanted = wantedBody(setting);
        return ['civilisation', 'realm_source', 'build_realms']
          .some(key => wanted[key] !== setting[key])
          || wanted.roads !== roadsOf(setting)
          || wanted.sea_lanes !== lanesOf(setting);
      }

      function roadsChanged(setting) {
        return Boolean(setting) && (draft(setting).roads !== roadsOf(setting)
          || draft(setting).lanes !== lanesOf(setting));
      }

      function rowMarkup(setting) {
        const choice = draft(setting);
        const cleared = setting.realm_source === 'authored' && setting.build_realms !== false;
        const busy = state.pending || setting.rebuilding;
        return `
          <div class="realms-row-head">
            <strong data-i18n="Realms &amp; settlements">Realms &amp; settlements</strong>
            <span class="realms-line" data-realms-line>${escape(summary(setting, { rebuilding: setting.rebuilding }))}</span>
            ${townsLine(setting) ? `<span class="realms-towns">${escape(townsLine(setting))}</span>` : ''}
            <span class="realms-towns" data-realms-roads>${escape(roadsLine(setting))}</span>
          </div>
          <div class="realms-actions">
            ${nationsButton()}
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Show or fold the settings for rebuilding realms, towns and routes." data-realms-action="change" aria-expanded="${state.open}" data-i18n="Change">Change</button>
            ${hierarchyButton()}
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Remove generated settlements, realms, languages and suggested lore. Keep the terrain and your own creations." data-realms-action="authored-world"${busy ? ' disabled' : ''} data-i18n="Keep terrain and use my own peoples and lore">Keep terrain and use my own peoples and lore</button>
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="clear"${cleared || busy || setting.civilisation === 'none' ? ' disabled' : ''}
              title="Towns, roads and ports stay; only your own realms are founded" data-i18n="Clear generated realms" data-i18n-attrs="title">Clear generated realms</button>
          </div>
          <div class="realms-form"${state.open ? '' : ' hidden'}>
            <label>${escape(t('Realms'))}
              <select data-tip="Choose which realms are generated or supplied by you when the peoples are rebuilt." data-realms-field="realms"${choice.towns === 'none' ? ' disabled' : ''}>${options(REALMS, choice.realms)}</select></label>
            <label>${escape(t('Towns and settlements'))}
              <select data-tip="Choose which settlements are generated or supplied by you when the peoples are rebuilt." data-realms-field="towns">${options(TOWNS, choice.towns)}</select></label>
            <label title="Your own roads are built with either of the first two" data-i18n-attrs="title">${escape(t('Roads'))}
              <select data-realms-field="roads">${options(ROADS, choice.roads)}</select></label>
            <label title="Your own sea lanes are laid with either of the first two" data-i18n-attrs="title">${escape(t('Sea lanes'))}
              <select data-realms-field="lanes">${options(LANES, choice.lanes)}</select></label>
            <p class="side-note realms-cost" data-realms-cost data-keep-note>${escape(costText(state.price))}</p>
            <button type="button" class="btn btn-primary btn-sm" data-tip="Rebuilds from the peoples onward; terrain, climate and rivers stay identical." data-realms-action="apply"${changed(setting) && !busy ? '' : ' disabled'} data-disabled-hint="Change a peoples setting above first." data-i18n="Rebuild the peoples">Rebuild the peoples</button>
          </div>`;
      }

      function panelMarkup(setting) {
        const cleared = setting.realm_source === 'authored';
        const busy = state.pending || setting.rebuilding;
        return `
          <p class="realms-line" data-realms-line>${escape(summary(setting, { rebuilding: setting.rebuilding }))}</p>
          <div class="realms-actions">
            ${nationsButton()}
            ${hierarchyButton()}
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="clear"${cleared || busy || setting.civilisation === 'none' ? ' disabled' : ''}
              title="Start from an empty map: every town stays, and only the realms you draw are founded." data-i18n="Clear generated realms" data-i18n-attrs="title">Clear generated realms</button>
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="keep"${!cleared || busy ? ' disabled' : ''}
              title="Grow the world's own realms again around the ones you draw." data-i18n="Keep generated realms" data-i18n-attrs="title">Keep generated realms</button>
          </div>`;
      }

      function loreMarkup(setting) {
        const cleared = setting.realm_source === 'authored';
        const busy = state.pending || setting.rebuilding;
        return `
          <p class="realms-line" data-realms-line>${escape(summary(setting, { rebuilding: setting.rebuilding }))}</p>
          <div class="le-row">
            ${nationsButton()}
            ${hierarchyButton()}
            <button type="button" class="btn btn-ghost btn-sm" data-tip="Show or fold the settings for rebuilding realms, towns and routes." data-realms-action="reveal" data-i18n="Change on the world dashboard">Change on the world dashboard</button>
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="clear"${cleared || busy || setting.civilisation === 'none' ? ' disabled' : ''} data-tip="Towns, roads and ports stay; only your own realms are founded" data-i18n="Clear generated realms">Clear generated realms</button>
          </div>`;
      }

      /* The head of the Sculptor's Road tool: whose roads this world has,
         and the one switch a world built without roads needs. */
      function roadsMarkup(setting) {
        const choice = draft(setting);
        const busy = state.pending || setting.rebuilding;
        return `
          <p class="realms-line" data-realms-line>${escape(setting.rebuilding ? t('Rebuilding the peoples…') : roadsLine(setting))}</p>
          <label>${escape(t('Roads on this world'))}
            <select data-realms-field="roads">${options(ROADS, choice.roads)}</select></label>
          <label>${escape(t('Sea lanes on this world'))}
            <select data-realms-field="lanes">${options(LANES, choice.lanes, true)}</select></label>
          <div class="realms-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="apply-roads"${roadsChanged(setting) && !busy ? '' : ' disabled'}
              title="Rebuilds from the peoples onward; terrain, climate and rivers stay identical." data-i18n="Rebuild the roads" data-i18n-attrs="title">Rebuild the roads</button>
          </div>`;
      }

      const VARIANTS = { row: rowMarkup, panel: panelMarkup, lore: loreMarkup, roads: roadsMarkup };

      function hosts() {
        return Array.from(doc.querySelectorAll?.('[data-realms-host]') || []);
      }

      function render() {
        syncWorld();
        const setting = current();
        for (const host of hosts()) {
          const variant = VARIANTS[host.dataset.realmsHost];
          if (!variant) continue;
          if (!setting) {
            host.hidden = true;
            host.innerHTML = '';
            continue;
          }
          host.hidden = false;
          // A select the author is choosing from is not pulled out from under them.
          const focused = host.contains?.(doc.activeElement) ? doc.activeElement?.dataset?.realmsField : null;
          host.innerHTML = variant(setting)
            + `<p class="side-note realms-status" role="status" aria-live="polite" data-realms-status>${escape(state.status)}</p>`;
          if (focused) host.querySelector?.(`[data-realms-field="${focused}"]`)?.focus?.();
        }
      }

      async function post(body) {
        const id = worldId();
        const response = await request(`/api/worlds/${encodeURIComponent(id)}/civilisation`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('the rebuild could not start'));
        return data;
      }

      /* What the choice on the form would cost, asked of the world itself. */
      async function refreshPrice() {
        const setting = current();
        if (!setting || !state.open) return;
        const wanted = wantedBody(setting);
        const key = `${worldId()}|${JSON.stringify(wanted)}`;
        if (key === state.priceKey) return;
        state.priceKey = key;
        const version = ++priceVersion;
        try {
          const data = await post({ preview: true, ...wanted });
          if (version !== priceVersion) return;
          state.price = data.price;
        } catch (_error) {
          state.price = null;
        }
        render();
      }

      async function apply(body, label) {
        const id = worldId();
        const setting = current();
        if (!id || !setting || state.pending) return null;
        state.pending = true;
        state.status = `${label}: starting the rebuild of the peoples…`;
        state.statusWorld = id;
        render();
        const releaseDrawing = context.holdWorldDrawing?.(id);
        let followed = false;
        try {
          const data = await post(body);
          state.applied = {
            world: id,
            setting: { civilisation: data.civilisation, realm_source: data.realm_source,
              build_realms: data.build_realms, roads: data.roads,
              ...(typeof data.sea_lanes === 'string' ? { sea_lanes: data.sea_lanes } : {}) },
          };
          state.draft = null;
          state.open = false;
          state.status = `${data.label}. ${costText(data.price)}`;
          announce('loading', data.label, costText(data.price));
          followed = await followJob(id, job => {
            if (worldId() !== id) return;
            state.applied = null;
            state.status = job.error || t('The rebuild could not finish.');
            render();
          }) === true;
          return data;
        } catch (error) {
          state.status = error.message;
          announce('unavailable', 'Realms & settlements', error.message);
          return null;
        } finally {
          if (!followed) releaseDrawing?.();
          state.pending = false;
          render();
        }
      }

      const clear = () => apply({ clear: true }, 'Clear generated realms');
      const keep = () => apply({ keep: true }, 'Keep generated realms');

      async function useOwnPeoples() {
        const id = worldId();
        const title = t('Keep terrain and use my own peoples and lore');
        const confirmed = await context.requestConfirmation?.({
          title, description: t('Remove generated settlements, realms, languages and suggested lore. Keep the terrain and your own creations.'),
          confirmLabel: t('Rebuild the peoples'),
        });
        if (confirmed && worldId() === id) await apply({ authored_world: true }, title);
      }

      function applyDraft() {
        const setting = current();
        if (!setting) return null;
        return apply(wantedBody(setting), 'Realms & settlements');
      }

      /* The Road tool's switches: only the roads and sea lanes change. */
      function applyRoads(roads, lanes) {
        const setting = current();
        if (!setting) return null;
        const choice = draft(setting);
        return apply(roadsRequest(roads || choice.roads, lanes || choice.lanes), 'Roads');
      }

      function open(show = true) {
        state.open = Boolean(show);
        render();
        if (state.open) {
          refreshPrice();
          doc.querySelector?.('[data-realms-host="row"] [data-realms-field="realms"]')?.focus?.();
        }
      }

      function onClick(event) {
        const control = event.target?.closest?.('[data-realms-action]');
        if (!control || control.disabled) return;
        const action = control.dataset.realmsAction;
        if (action === 'change') open(!state.open);
        else if (action === 'authored-world') useOwnPeoples();
        else if (action === 'clear') clear();
        else if (action === 'keep') keep();
        else if (action === 'apply') applyDraft();
        else if (action === 'apply-roads') applyRoads();
        else if (action === 'reveal') reveal();
        else if (action === 'divisions') context.openDivisions?.();
        else if (action === 'nations') context.openNations?.();
      }

      function onChange(event) {
        const field = event.target?.dataset?.realmsField;
        if (!field) return;
        const setting = current();
        if (!setting) return;
        draft(setting)[field] = event.target.value;
        render();
        refreshPrice();
      }

      function init() {
        if (initialized) return controller;
        initialized = true;
        doc.addEventListener?.('click', onClick);
        doc.addEventListener?.('change', onChange);
        return controller;
      }

      function dispose() {
        if (!initialized) return;
        initialized = false;
        doc.removeEventListener?.('click', onClick);
        doc.removeEventListener?.('change', onChange);
      }

      const controller = {
        init, dispose, render, open, clear, keep, apply: applyDraft, applyRoads,
        current: () => {
          const setting = current();
          return setting
            ? { ...setting, roads: roadsOf(setting), sea_lanes: lanesOf(setting) } : setting;
        },
        summary: () => summary(current(), { rebuilding: current()?.rebuilding }),
      };
      return controller;
    }

    return { REALMS, TOWNS, ROADS, LANES, realmsOf, roadsOf, lanesOf, roadsRequest,
      settingsFor, summary, townsLine, roadsLine, costText, create };
  }));
