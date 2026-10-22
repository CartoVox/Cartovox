/* Author-selected seed sources; automatic seeding remains owned by the search. */
(function attachAtlasCandidateSeeds(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCandidateSeeds = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function candidateSeedsModule() {
    'use strict';

    const ids = { mode: 'candidate-seed-source', seed: 'candidate-stream-seed', start: 'candidate-seed-start',
      step: 'candidate-seed-step', seeds: 'candidate-seed-list' };
    const defaults = { mode: 'auto', seed: '60613', start: '0', step: '1', seeds: '' };
    const MAX_SEED = 2147483647;
    const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;

    function snapshot(doc) {
      return Object.fromEntries(Object.entries(ids).map(([key, id]) => {
        const value = doc.getElementById?.(id)?.value;
        return [key, key === 'mode' ? (value || defaults[key]) : (value ?? defaults[key])];
      }));
    }

    function read(doc) {
      const raw = snapshot(doc);
      if (raw.mode === 'auto') return null;
      const number = (key, min = 0) => {
        const value = Number(raw[key]);
        if (String(raw[key]).trim() === '' || !Number.isSafeInteger(value) || value < min || value > MAX_SEED) {
          throw Error(t('Use whole-number seeds from 0 to 2,147,483,647 and a positive step.'));
        }
        return value;
      };
      if (raw.mode === 'stream') return { mode: 'stream', seed: number('seed') };
      if (raw.mode === 'sequential') return { mode: 'sequential', start: number('start'), step: number('step', 1) };
      if (raw.mode !== 'list') throw Error(t('Choose a supported seed source.'));
      const words = raw.seeds.split(/[,;\s]+/).filter(Boolean);
      const invalid = word => !/^\d+$/.test(word) || !Number.isSafeInteger(Number(word)) || Number(word) > MAX_SEED;
      if (!words.length || words.length > 512 || raw.seeds.length > 8192 || words.some(invalid)) {
        throw Error(t('Enter 1–512 whole-number world seeds, separated by spaces, commas, semicolons or new lines.'));
      }
      return { mode: 'list', seeds: [...new Set(words.map(Number))] };
    }

    function restore(doc, raw) {
      const values = raw && typeof raw === 'object' ? raw : {};
      for (const [key, id] of Object.entries(ids)) {
        const node = doc.getElementById?.(id);
        if (node) {
          node.value = key === 'seeds' && Array.isArray(values[key]) ? values[key].join(', ')
            : String(values[key] ?? defaults[key]);
        }
      }
    }

    function sync(doc, { busy = false, last = null } = {}) {
      const mode = snapshot(doc).mode;
      for (const key of ['stream', 'sequential', 'list']) {
        const panel = doc.getElementById?.(`candidate-seed-${key}-fields`);
        if (panel) panel.hidden = mode !== key;
      }
      const owner = { seed: 'stream', seeds: 'list', start: 'sequential', step: 'sequential' };
      for (const [key, id] of Object.entries(ids)) {
        const node = doc.getElementById?.(id);
        if (node) node.disabled = busy || (key !== 'mode' && mode !== owner[key]);
      }
      const repeat = doc.getElementById?.('candidate-seed-use-last');
      if (repeat) repeat.disabled = busy || !last || (!last.seed_plan && !Number.isSafeInteger(last.search_seed));
      const depth = doc.getElementById?.('candidate-search-depth');
      if (depth) depth.disabled = busy || mode === 'list';
      const depthField = doc.getElementById?.('candidate-search-depth-field');
      if (depthField) depthField.hidden = mode === 'list';
    }

    function useLast(doc, result) {
      const plan = result?.seed_plan
        || (Number.isSafeInteger(result?.search_seed) ? { mode: 'stream', seed: result.search_seed } : null);
      if (!plan) return false;
      restore(doc, { ...snapshot(doc), ...plan });
      return true;
    }

    return { snapshot, read, restore, sync, useLast };
  }));
