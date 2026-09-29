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
      return `${count} realm${count === 1 ? '' : 's'}`;
    }

    /** The world's realms in words: "Generated realms · 9 realms". */
    function summary(setting, options = {}) {
      if (!setting || setting.available === false) return '';
      if (options.rebuilding) return 'Rebuilding the peoples…';
      if (setting.civilisation === 'none') return 'No realms · no peoples, a physical world';
      const count = Math.max(0, Number(setting.counts?.realms) || 0);
      const realms = realmsOf(setting);
      if (realms === 'off') return 'No realms · realm borders are off';
      if (realms === 'authored') {
        return count ? `Only the realms you draw · ${realmCount(count)}`
          : 'Only the realms you draw · none drawn yet';
      }
      return count ? `Generated realms · ${realmCount(count)}` : 'No realms';
    }

    function townsLine(setting) {
      if (!setting || setting.available === false || setting.civilisation === 'none') return '';
      const row = TOWNS.find(item => item.value === setting.civilisation) || TOWNS[0];
      return `Towns: ${row.label.toLowerCase()}`;
    }

    function costText(price) {
      if (!price) return '';
      const seconds = Number(price.seconds);
      const about = Number.isFinite(seconds) && seconds > 0
        ? (seconds >= 90 ? `about ${Math.round(seconds / 60)} min` : `about ${seconds} s`) : '';
      return price.starts_at === 'peoples'
        ? `Rebuilds from the peoples onward${about ? `, ${about}` : ''}. Terrain, climate and rivers stay identical.`
        : `This world has no saved ground to start from (${price.reason || 'it was not kept'}), so the rebuild simulates the whole world${about ? `, ${about}` : ''}. Terrain comes out the same.`;
    }

    function options(rows, selected) {
      return rows.map(row => `<option value="${escape(row.value)}"${row.value === selected ? ' selected' : ''}>${escape(row.label)}</option>`).join('');
    }

    function create(context = {}) {
      const doc = context.document || globalThis.document || {};
      const request = context.fetch || ((...args) => globalThis.fetch(...args));
      const worldId = context.worldId || (() => null);
      const worldSetting = context.worldSetting || (() => null);
      const followJob = context.followJob || (() => {});
      const announce = context.announce || (() => {});
      const reveal = context.reveal || (() => {});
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
            .every(key => saved[key] === applied.setting[key]);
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
          state.draft = { realms: realmsOf(setting), towns: setting?.civilisation || 'full' };
        }
        return state.draft;
      }

      function changed(setting) {
        if (!setting) return false;
        const wanted = settingsFor(state.draft?.realms, state.draft?.towns, setting);
        return ['civilisation', 'realm_source', 'build_realms']
          .some(key => wanted[key] !== setting[key]);
      }

      function rowMarkup(setting) {
        const choice = draft(setting);
        const cleared = setting.realm_source === 'authored' && setting.build_realms !== false;
        const busy = state.pending || setting.rebuilding;
        return `
          <div class="realms-row-head">
            <strong>Realms &amp; settlements</strong>
            <span class="realms-line" data-realms-line>${escape(summary(setting, { rebuilding: setting.rebuilding }))}</span>
            ${townsLine(setting) ? `<span class="realms-towns">${escape(townsLine(setting))}</span>` : ''}
          </div>
          <div class="realms-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="change" aria-expanded="${state.open}">Change</button>
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="clear"${cleared || busy || setting.civilisation === 'none' ? ' disabled' : ''}
              title="Keep every town, road and port; found only the realms you draw (the Sculptor's Realm tool) or describe in the nation brief.">Clear generated realms</button>
          </div>
          <div class="realms-form"${state.open ? '' : ' hidden'}>
            <label>Realms
              <select data-realms-field="realms"${choice.towns === 'none' ? ' disabled' : ''}>${options(REALMS, choice.realms)}</select></label>
            <label>Towns and settlements
              <select data-realms-field="towns">${options(TOWNS, choice.towns)}</select></label>
            <p class="side-note realms-cost" data-realms-cost>${escape(costText(state.price))}</p>
            <button type="button" class="btn btn-primary btn-sm" data-realms-action="apply"${changed(setting) && !busy ? '' : ' disabled'}>Rebuild the peoples</button>
          </div>`;
      }

      function panelMarkup(setting) {
        const cleared = setting.realm_source === 'authored';
        const busy = state.pending || setting.rebuilding;
        return `
          <p class="realms-line" data-realms-line>${escape(summary(setting, { rebuilding: setting.rebuilding }))}</p>
          <div class="realms-actions">
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="clear"${cleared || busy || setting.civilisation === 'none' ? ' disabled' : ''}
              title="Start from an empty map: every town stays, and only the realms you draw are founded.">Clear generated realms</button>
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="keep"${!cleared || busy ? ' disabled' : ''}
              title="Grow the world's own realms again around the ones you draw.">Keep generated realms</button>
          </div>`;
      }

      function loreMarkup(setting) {
        const cleared = setting.realm_source === 'authored';
        const busy = state.pending || setting.rebuilding;
        return `
          <p class="realms-line" data-realms-line>${escape(summary(setting, { rebuilding: setting.rebuilding }))}</p>
          <div class="le-row">
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="reveal">Change on the world dashboard</button>
            <button type="button" class="btn btn-ghost btn-sm" data-realms-action="clear"${cleared || busy || setting.civilisation === 'none' ? ' disabled' : ''}>Clear generated realms</button>
          </div>`;
      }

      const VARIANTS = { row: rowMarkup, panel: panelMarkup, lore: loreMarkup };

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
        if (!response.ok) throw new Error(data.error || 'the rebuild could not start');
        return data;
      }

      /* What the choice on the form would cost, asked of the world itself. */
      async function refreshPrice() {
        const setting = current();
        if (!setting || !state.open) return;
        const wanted = settingsFor(state.draft?.realms, state.draft?.towns, setting);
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
        try {
          const data = await post(body);
          state.applied = {
            world: id,
            setting: { civilisation: data.civilisation, realm_source: data.realm_source,
              build_realms: data.build_realms },
          };
          state.draft = null;
          state.open = false;
          state.status = `${data.label}. ${costText(data.price)}`;
          announce('loading', data.label, costText(data.price));
          followJob();
          return data;
        } catch (error) {
          state.status = error.message;
          announce('unavailable', 'Realms & settlements', error.message);
          return null;
        } finally {
          state.pending = false;
          render();
        }
      }

      const clear = () => apply({ clear: true }, 'Clear generated realms');
      const keep = () => apply({ keep: true }, 'Keep generated realms');

      function applyDraft() {
        const setting = current();
        if (!setting) return null;
        return apply(settingsFor(state.draft?.realms, state.draft?.towns, setting), 'Realms & settlements');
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
        else if (action === 'clear') clear();
        else if (action === 'keep') keep();
        else if (action === 'apply') applyDraft();
        else if (action === 'reveal') reveal();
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
        init, dispose, render, open, clear, keep, apply: applyDraft,
        current, summary: () => summary(current(), { rebuilding: current()?.rebuilding }),
      };
      return controller;
    }

    return { REALMS, TOWNS, realmsOf, settingsFor, summary, townsLine, costText, create };
  }));
