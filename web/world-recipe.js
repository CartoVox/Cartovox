/* CartoVox world recipes: one file that rebuilds a world somewhere else.

   A settings recipe holds the changes an author made to a preset. A world
   recipe holds everything a generation was made from — seed, preset, those
   changes, the World Brief, the realm roster, tectonic intent, output
   options and the foundation map — so a world can be handed to another
   author, or rebuilt exactly, from one JSON file. The server validates the
   file with the same normalisers it uses for live input; this module only
   moves the result onto the Create sheet, in the order the sheet expects. */
(function attachAtlasWorldRecipe(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldRecipe = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function worldRecipeModule() {
    'use strict';
    const Helpers = typeof module !== 'undefined' && module.exports
      ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    const RECIPE_KIND = 'cartovox-world-recipe';
    const MAX_RECIPE_BYTES = 384 * 1024 * 1024;
    const MAX_CODE_CHARS = 16384;

    function slug(value) {
      return String(value || '').replace(/[^a-z0-9]+/gi, '-')
        .replace(/^-+|-+$/g, '').toLowerCase();
    }

    function fileName(recipe) {
      const name = slug(recipe?.world_name || recipe?.source_world?.name)
        || 'atlas-world';
      const seed = Number.isInteger(recipe?.seed) ? `-seed-${recipe.seed}` : '';
      return `${name}${seed}.atlas-recipe.json`;
    }

    /** The cheap checks a client can make before asking the server. */
    function shapeProblems(raw) {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
        return ['A world recipe must be a JSON object.'];
      }
      if (raw.kind !== RECIPE_KIND) {
        if (raw.overrides && typeof raw.overrides === 'object' && !('seed' in raw)) {
          return ['This is a settings recipe, not a world recipe. Use Import recipe for it.'];
        }
        return ['This file is not a CartoVox world recipe.'];
      }
      return [];
    }

    /** One sentence for a confirmation dialog, from the server's summary. */
    function describe(summary, options = {}) {
      if (!summary) return '';
      const includeSeed = options.includeSeed !== false;
      const parts = [];
      if (includeSeed && Number.isInteger(summary.seed)) parts.push(`seed ${summary.seed}`);
      parts.push(`the ${summary.preset || 'balanced'} preset`);
      if (summary.override_count) {
        parts.push(`${summary.override_count} changed setting${
          summary.override_count === 1 ? '' : 's'}`);
      }
      if (summary.has_brief) parts.push(summary.has_thesis ? 'the World Brief and thesis' : 'the World Brief');
      else parts.push('an empty World Brief, as the recipe has none');
      if (summary.realm_count) {
        parts.push(`a realm roster of ${summary.realm_count} realm${summary.realm_count === 1 ? '' : 's'}`);
      }
      if (summary.has_tectonic_intent) parts.push('a tectonic intent');
      if (summary.has_terrain) {
        parts.push(summary.terrain_drawn
          ? 'the hand-drawn foundation (you confirm its coastline again)'
          : 'the terrain foundation, including saved sculpting when exported (you confirm its coastline again)');
      }
      parts.push((summary.tier === 'sketch' ? 'Sketch output'
        : summary.tier === 'quick' ? 'Quick output' : 'full output'));
      const last = parts.pop();
      const list = parts.length ? `${parts.join(', ')} and ${last}` : last;
      return `Loads ${list} onto the Create sheet. ${includeSeed && Number.isInteger(summary.seed)
        ? 'The same seed is restored. Rebuild maps carrying a saved world keep rivers, settlements, names and lore; terrain-only imports simulate features again.'
        : 'Without the seed you get a different world built the same way.'} Nothing generates until you ask.`;
    }

    function create(context = {}) {
      const doc = context.document || {};
      const state = context.state || {};
      const request = context.fetch;
      if (typeof request !== 'function') {
        throw new TypeError('AtlasWorldRecipe needs a fetch function');
      }
      const BlobClass = context.Blob;
      const urlApi = context.URL || {};
      const FileReaderClass = context.FileReader;
      const requestConfirmation = context.requestConfirmation || (async () => true);
      const announce = context.announce || (() => {});
      const setStatus = context.setStatus || (() => {});
      const hooks = context.hooks || {};
      const clipboard = context.clipboard;
      const removeListeners = [];
      let initialized = false;
      let busy = false;
      const trackWork = (task, options) => Helpers.trackWork(task, options, doc);

      function node(id) {
        return doc.getElementById?.(id) || null;
      }

      function listen(target, name, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(name, handler);
        removeListeners.push(() => target.removeEventListener?.(name, handler));
      }

      /* The world's terrain as it stands now (Replicate's exact copy), or
         the foundation it was built from (another like it: an imported or
         drawn map again, a generated world's seed-free inputs alone).
         Replicate names the world (`reference`) and the studio reads its
         ground itself; an exported file carries it. */
      async function fetchWorldRecipe(worldId, currentTerrain = true, reference = false) {
        const embed = currentTerrain && reference ? 'embed_terrain=0' : 'embed_terrain=1';
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/recipe?${embed}${currentTerrain ? '&terrain=current' : ''}`);
        const data = await response.json();
        if (!response.ok) {
          throw new Error(data.error || 'This world did not save what it was built with.');
        }
        return data;
      }

      async function inspect(raw) {
        const response = await request('/api/recipe/inspect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ recipe: raw }),
        });
        const data = await response.json();
        if (!response.ok && !Array.isArray(data.problems)) {
          throw new Error(data.error || 'The recipe could not be checked.');
        }
        return data;
      }

      function download(recipe) {
        if (!BlobClass || !urlApi.createObjectURL) return false;
        const blob = new BlobClass([JSON.stringify(recipe, null, 2)],
          { type: 'application/json' });
        const url = urlApi.createObjectURL(blob);
        const link = doc.createElement?.('a');
        if (!link) return false;
        link.href = url;
        link.download = fileName(recipe);
        link.click?.();
        urlApi.revokeObjectURL?.(url);
        return true;
      }

      async function exportWorld(worldId, options = {}) {
        if (!worldId) return null;
        try {
          // The Compendium owns the button (passed as options.control); the recipe
          // packs the foundation map, so a held notice covers a long read.
          const recipe = await trackWork(() => fetchWorldRecipe(worldId), {
            control: options.control, working: options.control ? 'Exporting…' : '',
            notice: { title: 'Still packing the world recipe',
                      detail: 'The seed, settings and foundation map are being written into one file.' } });
          if (!download(recipe)) throw new Error('Could not start the download.');
          const notes = (recipe.notes || []).length
            ? ` ${recipe.notes.length} note${recipe.notes.length === 1 ? '' : 's'} inside say what it cannot carry.`
            : '';
          setStatus(`Exported ${fileName(recipe)}. It holds the seed, preset, settings, World Brief, realm roster, saved terrain and authored features. Saved rivers, settlements, names and lore travel with the world.${notes}`);
          announce('completed', 'World recipe exported', fileName(recipe),
            'Anyone with CartoVox can import it in Create to rebuild this world.');
          return recipe;
        } catch (error) {
          setStatus(error.message);
          announce('failed', 'World recipe could not be exported', error.message,
            'The world is unchanged.');
          return null;
        }
      }

      /** Move a validated recipe onto the Create sheet, in dependency order:
          preset first (it decides the settings schema), then the planet type
          before the brief (so authored choices compare to its starter),
          together they decide where every setting starts (
          world/composition.py), then the Advanced settings on top of them,
          then everything else. */
      async function apply(recipe, options = {}) {
        const includeSeed = options.includeSeed !== false;
        const applied = [];
        if (!options.stay) hooks.switchTab?.('explorer');
        hooks.syncPresetUI?.(recipe.preset);
        await hooks.applyPlanetProfile?.(recipe.planet_profile || 'earthlike');
        // The confirmation says the brief is replaced, so a recipe without
        // one replaces it with an empty one: every control at its default,
        // no thesis, tongues, placed climates or areas. Skipping the fill
        // left the last session's brief on the sheet to build with.
        hooks.fillBrief?.(recipe.brief || {});
        await hooks.loadSettingsSchema?.({ reset: true, values: recipe.overrides || {} });
        applied.push(`${recipe.preset} preset`);
        const count = Object.keys(recipe.overrides || {}).length;
        if (count) applied.push(`${count} setting${count === 1 ? '' : 's'}`);
        if (includeSeed && Number.isInteger(recipe.seed)) {
          hooks.setSeed?.(recipe.seed);
          applied.push(`seed ${recipe.seed}`);
        }
        applied.push(recipe.brief ? 'World Brief' : 'empty World Brief');
        if (recipe.planet_profile) applied.push('planet type');
        const realms = hooks.applyNationBrief?.(recipe.nation_brief || null);
        if (realms) applied.push(`realm roster (${realms} realm${realms === 1 ? '' : 's'})`);
        const intent = hooks.applyTectonicIntent?.(recipe.tectonic_intent || null);
        if (intent) applied.push('tectonic intent');
        if (recipe.terrain_import?.data_url || recipe.terrain_import?.source_world) {
          hooks.restoreTerrainUpload?.(recipe.terrain_import);
          applied.push(recipe.terrain_import.drawn ? 'drawn foundation' : 'foundation map');
        } else {
          hooks.clearTerrainImport?.();
        }
        // A recipe without them leaves the Candidates step's own.
        if (recipe.variation_choices && hooks.applyVariationChoices?.(recipe.variation_choices)) {
          applied.push('variation choices');
        }
        hooks.applyGenerationOptions?.({
          tier: recipe.tier, atlas: recipe.atlas,
          memory_profile: recipe.memory_profile,
          atlas_options: recipe.atlas_options,
        });
        hooks.updateOverrideCount?.();
        hooks.renderCreateContractInputs?.();
        hooks.loadCreationChecklist?.();
        return applied;
      }

      async function confirmAndApply(result, options = {}) {
        const problems = result?.problems || [];
        if (!result?.recipe || problems.length) {
          const message = problems[0] || 'The recipe could not be read.';
          setStatus(message);
          announce('failed', 'World recipe not loaded', message,
            'Your Create sheet is unchanged.');
          return null;
        }
        const summary = result.summary || {};
        const notes = result.notes || [];
        const label = options.label
          || summary.world_name || result.recipe.source_world?.name || 'this recipe';
        const confirmed = await requestConfirmation({
          eyebrow: options.eyebrow || 'World recipe',
          title: `Load ${label} into Create?`,
          description: [describe(summary, options)]
            .concat(notes.length ? [`Notes: ${notes.join(' ')}`] : [])
            .concat(['This replaces the World Brief, realm roster, tectonic intent, imported terrain and settings currently on the sheet.'])
            .join(' '),
          confirmLabel: options.confirmLabel || 'Load into Create',
        });
        if (!confirmed) return null;
        busy = true;
        try {
          const applied = await apply(result.recipe, options);
          const terrainNote = result.recipe.terrain_import?.data_url || result.recipe.terrain_import?.source_world
            ? ' Confirm the foundation coastline in Advanced settings before generating.'
            : '';
          setStatus(`Loaded ${label}: ${applied.join(', ')}.${terrainNote}`);
          announce('completed', `Loaded ${label}`, applied.join(', '),
            `${terrainNote.trim() || 'Nothing generates until you ask.'}${
              notes.length ? ` ${notes.join(' ')}` : ''}`);
          return applied;
        } finally {
          busy = false;
        }
      }

      async function replicateWorld(worldId, options = {}) {
        if (!worldId || busy) return null;
        let result;
        try {
          result = await trackWork(async () => inspect(
            await fetchWorldRecipe(worldId, options.currentTerrain !== false, true)), {
            control: options.control, working: options.control ? 'Reading…' : '',
            notice: { title: 'Still reading the world recipe',
                      detail: 'The recipe is being read and checked before it is offered to Create.' } });
        } catch (error) {
          setStatus(error.message);
          announce('failed', 'World recipe could not be opened', error.message,
            'The source world and your Create sheet are unchanged.');
          return null;
        }
        // A Library card names its own world; the open world names itself.
        const name = options.label || state.activeWorldData?.name || result.summary?.world_name || worldId;
        return confirmAndApply(result, {
          includeSeed: options.includeSeed !== false,
          label: name,
          eyebrow: options.eyebrow || 'Replicate this world',
          confirmLabel: 'Load into Create',
        });
      }

      function readFileText(file) {
        return new Promise((resolve, reject) => {
          if (!FileReaderClass) { reject(new Error('The browser could not read that file.')); return; }
          const reader = new FileReaderClass();
          reader.onload = () => resolve(String(reader.result || ''));
          reader.onerror = () => reject(new Error('The browser could not read that file.'));
          reader.readAsText(file);
        });
      }

      /* A parsed recipe object: shape check, server validation, confirm,
         apply. Returns what was applied and the validated recipe. */
      async function importRaw(raw, options = {}) {
        if (busy) return null;
        const shape = shapeProblems(raw);
        if (shape.length) {
          setStatus(shape[0]);
          return null;
        }
        let result;
        try {
          result = await trackWork(() => inspect(raw), {
            notice: { title: 'Still checking the recipe',
                      detail: 'The recipe is being checked against this build before it is offered to Create.' } });
        } catch (error) {
          setStatus(error.message);
          return null;
        }
        const applied = await confirmAndApply(result, {
          includeSeed: options.includeSeed !== false,
          label: options.label || raw.world_name || 'this recipe',
          eyebrow: options.eyebrow || 'Import recipe',
          confirmLabel: options.confirmLabel || 'Load into Create',
        });
        return applied
          ? { applied, recipe: result.recipe, summary: result.summary, notes: result.notes }
          : null;
      }

      async function importFile(file) {
        if (!file || busy) return null;
        if (file.size > MAX_RECIPE_BYTES) {
          setStatus(`That file is larger than the ${Math.round(MAX_RECIPE_BYTES / 1024 / 1024)} MB a world recipe may be.`);
          return null;
        }
        let raw;
        try {
          raw = JSON.parse(await readFileText(file));
        } catch (error) {
          setStatus(error.message === 'The browser could not read that file.'
            ? error.message : 'That file is not valid JSON.');
          return null;
        }
        return importRaw(raw, {
          includeSeed: true,
          label: raw.world_name || file.name,
          eyebrow: 'Import recipe',
          confirmLabel: 'Load into Create',
        });
      }

      async function codeRequest(action, body) {
        const response = await request(`/api/recipe/code/${action}`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || 'The sharing code could not be read.');
        return result;
      }

      /* `control` is the button pressed: Advanced's own, or the Build
         step's beside the seed, which says on itself that it copied. */
      async function createCode(control = node('btn-settings-copy-code')) {
        if (busy) return null;
        busy = true;
        try {
          const recipe = hooks.collectWorldRecipe?.();
          if (!recipe) throw new Error('The Create sheet could not be read.');
          const result = await trackWork(() => codeRequest('encode', { recipe }), {
            control, working: 'Creating code…',
          });
          const field = node('settings-recipe-code');
          if (field) { field.value = result.code; field.focus?.(); field.select?.(); }
          let copied = false;
          try { if (clipboard?.writeText) { await clipboard.writeText(result.code); copied = true; } }
          catch (_error) { /* The selectable field remains available without clipboard access. */ }
          if (control?.id === 'btn-copy-recipe-code') sayCopied(control, copied);
          setStatus(`${copied ? 'Copied' : 'Created'} a sharing code for this Create sheet. ${
            copied ? 'Paste it into another CartoVox Create sheet.' : 'Copy the code from the box.'} It carries the seed and inputs; results can change between generator versions.`);
          return result.code;
        } catch (error) {
          setStatus(error.message);
          return null;
        } finally {
          busy = false;
        }
      }

      async function importCode(value = node('settings-recipe-code')?.value, options = {}) {
        if (busy) return null;
        if (typeof value !== 'string' || !value.trim() || value.length > MAX_CODE_CHARS) {
          setStatus(`Paste a complete sharing code of at most ${MAX_CODE_CHARS} characters.`);
          return null;
        }
        busy = true;
        try {
          const result = await trackWork(() => codeRequest('decode', { code: value }), {
            control: options.control || node('btn-settings-load-code'), working: 'Checking code…',
          });
          return await confirmAndApply(result, {
            label: result.summary?.world_name || 'this sharing code',
            eyebrow: 'Recipe sharing code',
          });
        } catch (error) {
          setStatus(error.message);
          // Away from Advanced's recipe box its status line is out of
          // sight, so the reason is said where the author is.
          if (options.loud) {
            announce('failed', 'Sharing code not loaded', error.message, 'Your Create sheet is unchanged.');
          }
          return null;
        } finally {
          busy = false;
        }
      }

      /* The Build step has no recipe box to show the code in, so its
         button says it copied, or where the code is when the clipboard is
         out of reach. */
      let copiedTimer = null;
      function sayCopied(button, copied) {
        const label = button.querySelector?.('span') || button;
        if (!button.dataset.label) button.dataset.label = label.textContent;
        label.textContent = copied ? t('Copied') : t('In Advanced › Recipes');
        if (copiedTimer) clearTimeout(copiedTimer);
        copiedTimer = setTimeout(() => { label.textContent = button.dataset.label; }, 2400);
      }

      /* A sharing code pasted into the description is a code, not a story:
         it is offered as one (decoded, then the usual confirmation), and
         the description is left as it was. */
      function isSharingCode(text) {
        const value = String(text || '').trim();
        return value.length <= MAX_CODE_CHARS && /^CVX\d+\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)?$/.test(value);
      }

      function onDescriptionPaste(event) {
        if (event.target?.id !== 'brief-thesis') return;
        const text = event.clipboardData?.getData?.('text') || '';
        if (!isSharingCode(text)) return;
        event.preventDefault?.();
        importCode(text.trim(), { loud: true });
      }

      function init() {
        if (initialized) return true;
        // On the document: the description's markup mounts with Create.
        listen(doc, 'paste', onDescriptionPaste);
        listen(node('btn-settings-copy-code'), 'click', () => createCode());
        listen(node('btn-copy-recipe-code'), 'click', event => createCode(event.currentTarget));
        listen(node('btn-settings-load-code'), 'click', () => importCode());
        initialized = true;
        return true;
      }

      function dispose() {
        removeListeners.splice(0).forEach(remove => remove());
        initialized = false;
      }

      return Object.freeze({
        init,
        dispose,
        exportWorld,
        replicateWorld,
        importFile,
        importRaw,
        createCode,
        importCode,
        isSharingCode,
        inspect,
        apply,
        confirmAndApply,
        get busy() { return busy; },
      });
    }

    return { create, fileName, shapeProblems, describe, RECIPE_KIND, MAX_RECIPE_BYTES, MAX_CODE_CHARS };
  }));
