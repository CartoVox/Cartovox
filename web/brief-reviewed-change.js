/* Calculate, review, then apply: the one lifecycle an area's size and its
   position from reference places share (brief-sizing.js,
   brief-positioning.js).

   The server owns every limit and every calculation, so nothing here
   repeats them: a refused request shows the server's own words, already in
   the reader's language (world/ui_text.py). A result applies only while the
   inputs it was calculated from still stand, and a late answer never lands
   on newer work. */
(function attachAtlasBriefReviewedChange(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasBriefReviewedChange = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function briefReviewedChangeModule() {
    'use strict';

    const copy = value => JSON.parse(JSON.stringify(value));

    /* `capture(id)` is the request body (it throws for a field that is not a
       number) and `send(payload)` posts it to the panel's own route;
       `accept(answer, payload)` keeps what Apply may write, plus an
       optional `summary`, and throws when the answer is not that shape;
       `initial(id)` is a new draft. `failed` and `stale` are the panel's
       own words for an unreadable answer and for inputs that moved. */
    function create(context = {}) {
      const drafts = new Map();
      let active = true;
      const current = id => (context.rows?.() || []).find(row => row.region.id === id);
      const refresh = () => context.sync?.(context.host?.());

      function draft(id) {
        if (!drafts.has(id)) drafts.set(id, { ...context.initial(id), token: 0 });
        return drafts.get(id);
      }

      function signature(id) {
        return JSON.stringify({ payload: context.capture(id), region: current(id)?.region });
      }

      /** Whether the row's result still answers its inputs. */
      function ready(id) {
        const row = draft(id);
        try {
          return Boolean(row.result && row.signature === signature(id));
        } catch (_error) {
          return false; // Calculate reports the field to fix.
        }
      }

      /** A field changed: the last answer no longer stands. */
      function edit(id, patch) {
        Object.assign(draft(id), patch, { result: null, summary: null, error: '', applied: false });
        draft(id).token += 1;
        refresh();
      }

      async function calculate(id) {
        const row = draft(id);
        const token = ++row.token;
        Object.assign(row, { busy: true, result: null, summary: null, error: '', applied: false });
        refresh();
        try {
          const payload = context.capture(id);
          const key = signature(id);
          const response = await context.send(payload);
          const answer = await response.json();
          if (!active || token !== row.token || !current(id)) return;
          if (!response.ok) throw new Error(answer?.error || context.failed);
          if (key !== signature(id)) throw new Error(context.stale);
          const { summary = null, ...result } = context.accept(answer, payload);
          Object.assign(row, { result, summary, signature: key });
        } catch (error) {
          if (active && token === row.token && current(id)) row.error = String(error.message || error);
        } finally {
          if (active && current(id)) {
            row.busy = false;
            refresh();
          }
        }
      }

      function applyResult(id) {
        const row = draft(id);
        if (row.busy) return;
        if (!ready(id)) {
          row.error = context.stale;
          refresh();
          return;
        }
        try {
          context.apply?.(current(id), copy(row.result));
          Object.assign(row, { result: null, summary: null, applied: true, error: '' });
          context.render?.();
        } catch (error) {
          row.error = String(error.message || error);
          refresh();
        }
      }

      /** The panel's two buttons; false when the click was not for them. */
      function click(event, selectors) {
        const calculateButton = event.target?.closest?.(selectors.calculate);
        const applyButton = event.target?.closest?.(selectors.apply);
        if (!calculateButton && !applyButton) return false;
        const id = event.target.closest('[data-place-id]')?.dataset.placeId;
        if (calculateButton) {
          if (!draft(id).busy) context.trackWork?.(() => calculate(id), { control: calculateButton, notice: false });
        } else applyResult(id);
        return true;
      }

      return Object.freeze({
        draft, current, ready, edit, calculate, applyResult, click,
        init: () => { active = true; },
        dispose: () => { active = false; drafts.clear(); },
      });
    }

    /** A number the author typed, or an error naming the field to fix. */
    function number(value, message) {
      const parsed = Number(value);
      if (!String(value ?? '').trim() || !Number.isFinite(parsed)) throw new Error(message);
      return parsed;
    }

    /** A finite number in an answer, or the panel's own "could not" error. */
    function finite(value, message) {
      if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(message);
      return value;
    }

    return { create, number, finite };
  }));
