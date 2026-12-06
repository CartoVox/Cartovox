/* How many undo steps editors keep: Settings › Performance, "Undo steps
   editors remember" (workspace.undoDepth). Each editor keeps the number
   that suits its own steps -- a sky editor's are small, a canvas's large --
   and asks here for that number scaled to the author's choice, at the
   moment it trims, so a change applies without a reload. */
(function attachAtlasUndoDepth(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasUndoDepth = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function undoDepthModule() {
  'use strict';
  const FACTORS = Object.freeze({ light: 0.5, standard: 1, deep: 4 });
  /* Fewer never drops an editor below a handful of steps. */
  const FLOOR = 5;

  function choice() {
    const value = globalThis.atlasAppSettings?.get?.()?.workspace?.undoDepth;
    return Object.prototype.hasOwnProperty.call(FACTORS, value) ? value : 'standard';
  }

  /** An editor's own step count, scaled to the author's choice. */
  function steps(base, depth = choice()) {
    const count = Math.max(1, Math.round(Number(base) || 1));
    const factor = FACTORS[depth] ?? 1;
    if (factor === 1) return count;
    return Math.max(Math.min(count, FLOOR), Math.round(count * factor));
  }

  /** The bytes one document's history kept between sessions may take. */
  function bytes(base, depth = choice()) {
    const factor = FACTORS[depth] ?? 1;
    return Math.round(Number(base) * Math.min(factor, 2));
  }

  return { steps, bytes, choice, FACTORS };
}));
