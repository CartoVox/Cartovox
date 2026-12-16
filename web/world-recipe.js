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
        return [t('A world recipe must be a JSON object.')];
      }
      if (raw.kind !== RECIPE_KIND) {
        if (raw.overrides && typeof raw.overrides === 'object' && !('seed' in raw)) {
          return [t('This is a settings recipe, not a world recipe. Use Import recipe for it.')];
        }
        return [t('This file is not a CartoVox world recipe.')];
      }
      return [];
    }

    /** One sentence for a confirmation dialog, from the server's summary. */
    function describe(summary, options = {}) {
      if (!summary) return '';
      const includeSeed = options.includeSeed !== false;
      const parts = [];
      if (includeSeed && Number.isInteger(summary.seed)) parts.push(t('seed {seed}', { seed: summary.seed }));
      parts.push(t('the {preset} preset', { preset: summary.preset || 'balanced' }));
      if (summary.override_count) {
        parts.push(summary.override_count === 1 ? t('1 changed setting')
          : t('{count} changed settings', { count: summary.override_count }));
      }
      if (summary.has_brief) parts.push(summary.has_thesis ? t('the World Brief and thesis') : t('the World Brief'));
      else parts.push(t('an empty World Brief, as the recipe has none'));
      if (summary.realm_count) {
        parts.push(summary.realm_count === 1 ? t('a realm roster of 1 realm')
          : t('a realm roster of {count} realms', { count: summary.realm_count }));
      }
      if (summary.has_tectonic_intent) parts.push(t('a tectonic intent'));
      if (summary.has_terrain) {
        parts.push(summary.terrain_drawn
          ? t('the hand-drawn foundation (you confirm its coastline again)')
          : t('the terrain foundation, including saved sculpting when exported (you confirm its coastline again)'));
      }
      parts.push((summary.tier === 'sketch' ? t('Sketch output')
        : summary.tier === 'quick' ? t('Quick output') : t('full output')));
      const last = parts.pop();
      const list = parts.length ? t('{items} and {last}', { items: parts.join(', '), last }) : last;
      return [t('Loads {list} onto the Create sheet.', { list }),
        includeSeed && Number.isInteger(summary.seed)
          ? t('The same seed is restored. Rebuild maps carrying a saved world keep rivers, settlements, names and lore; terrain-only imports simulate features again.')
          : t('Without the seed you get a different world built the same way.'),
        t('Nothing generates until you ask.')].join(' ');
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
          throw new Error(data.error || t('This world did not save what it was built with.'));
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
          throw new Error(data.error || t('The recipe could not be checked.'));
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
            control: options.control, working: options.control ? t('Exporting…') : '',
            notice: { title: t('Still packing the world recipe'),
                      detail: t('The seed, settings and foundation map are being written into one file.') } });
          if (!download(recipe)) throw new Error(t('Could not start the download.'));
          const count = (recipe.notes || []).length;
          const notes = !count ? ''
            : ` ${count === 1 ? t('1 note inside says what it cannot carry.')
              : t('{count} notes inside say what it cannot carry.', { count })}`;
          setStatus(`${t('Exported {file}. It holds the seed, preset, settings, World Brief, realm roster, saved terrain and authored features. Saved rivers, settlements, names and lore travel with the world.', { file: fileName(recipe) })}${notes}`);
          announce('completed', t('World recipe exported'), fileName(recipe),
            t('Anyone with CartoVox can import it in Create to rebuild this world.'));
          return recipe;
        } catch (error) {
          setStatus(error.message);
          announce('failed', t('World recipe could not be exported'), error.message,
            t('The world is unchanged.'));
          return null;
        }
      }

      // The form fills in defaults (and generated plate IDs). Bind the
      // accepted shape to the restored sheet, but send its original inputs.
      let shaped = null;
      function structural(sheet) {
        return { brief: sheet.brief ?? null, overrides: sheet.overrides || {},
          planet_profile: sheet.planet_profile ?? null, tectonic_intent: sheet.tectonic_intent ?? null };
      }
      function candidateFor(seed, preset, sheet) {
        if (!shaped || seed !== shaped.seed || preset !== shaped.preset
            || shaped.signature !== JSON.stringify(structural(sheet))) return null;
        const currentUpload = state.terrainImportUpload?.upload_id
          || state.terrainImportUpload?.data_url || state.terrainImportUpload?.source_world;
        if (shaped.upload !== currentUpload) return null;
        return shaped.fields;
      }

      /** Move a validated recipe onto the Create sheet, in dependency order:
          preset first (it decides the settings schema), then the planet type
          before the brief (so authored choices compare to its starter),
          together they decide where every setting starts (
          world/composition.py), then the Advanced settings on top of them,
          then everything else. */
      async function apply(recipe, options = {}) {
        shaped = null;
        const includeSeed = options.includeSeed !== false;
        const applied = [];
        if (!options.stay) hooks.switchTab?.('explorer');
        // A recipe answers "How do you want to begin?": on a first visit the
        // chooser is put away rather than left over the loaded sheet.
        hooks.settleCreateRoute?.();
        hooks.syncPresetUI?.(recipe.preset);
        await hooks.applyPlanetProfile?.(recipe.planet_profile || 'earthlike');
        // The confirmation says the brief is replaced, so a recipe without
        // one replaces it with an empty one: every control at its default,
        // no thesis, tongues, placed climates or areas. Skipping the fill
        // left the last session's brief on the sheet to build with.
        hooks.fillBrief?.(recipe.brief || {});
        await hooks.loadSettingsSchema?.({ reset: true, values: recipe.overrides || {} });
        applied.push(t('{preset} preset', { preset: recipe.preset }));
        const count = Object.keys(recipe.overrides || {}).length;
        if (count) applied.push(count === 1 ? t('1 setting') : t('{count} settings', { count }));
        if (includeSeed && Number.isInteger(recipe.seed)) {
          hooks.setSeed?.(recipe.seed);
          applied.push(t('seed {seed}', { seed: recipe.seed }));
        }
        applied.push(recipe.brief ? t('World Brief') : t('empty World Brief'));
        if (recipe.planet_profile) applied.push(t('planet type'));
        const realms = hooks.applyNationBrief?.(recipe.nation_brief || null);
        if (realms) applied.push(realms === 1 ? t('realm roster (1 realm)') : t('realm roster ({count} realms)', { count: realms }));
        const intent = hooks.applyTectonicIntent?.(recipe.tectonic_intent || null);
        if (intent) applied.push(t('tectonic intent'));
        if (recipe.terrain_import?.upload_id || recipe.terrain_import?.data_url || recipe.terrain_import?.source_world) {
          hooks.restoreTerrainUpload?.(recipe.terrain_import);
          applied.push(recipe.terrain_import.drawn ? t('drawn foundation') : t('foundation map'));
        } else {
          hooks.clearTerrainImport?.();
        }
        // A recipe without them leaves the Candidates step's own.
        if (recipe.variation_choices && hooks.applyVariationChoices?.(recipe.variation_choices)) {
          applied.push(t('variation choices'));
        }
        hooks.applyGenerationOptions?.({
          tier: recipe.tier, atlas: recipe.atlas,
          memory_profile: recipe.memory_profile,
          atlas_options: recipe.atlas_options,
          ...(recipe.fit ? { fit_budget_bytes: recipe.fit_budget_bytes } : {}),
        });
        hooks.updateOverrideCount?.();
        hooks.renderCreateContractInputs?.();
        hooks.loadCreationChecklist?.();
        if (includeSeed && (recipe.workshop_shape || recipe.candidate_shape) && (!recipe.terrain_import || recipe.own_map === 'copy')) {
          shaped = { seed: recipe.seed, preset: recipe.preset,
            upload: recipe.terrain_import?.upload_id || recipe.terrain_import?.data_url || recipe.terrain_import?.source_world,
            signature: JSON.stringify(structural(hooks.collectWorldRecipe?.() || recipe)),
            fields: { ...structural(recipe),
              ...(recipe.workshop_shape ? {workshop_shape: recipe.workshop_shape, atlas:false, tier:recipe.tier} : {}),
              ...(recipe.terrain_import ? { own_map: 'copy', own_stamp: recipe.own_stamp } : {}), candidate: recipe.candidate, candidate_shape: recipe.candidate_shape } };
        }
        return applied;
      }

      async function confirmAndApply(result, options = {}) {
        const problems = result?.problems || [];
        if (!result?.recipe || problems.length) {
          const message = problems[0] || t('The recipe could not be read.');
          setStatus(message);
          announce('failed', t('World recipe not loaded'), message,
            t('Your Create sheet is unchanged.'));
          return null;
        }
        const summary = result.summary || {};
        const notes = result.notes || [];
        const label = options.label
          || summary.world_name || result.recipe.source_world?.name || t('this recipe');
        const confirmed = await requestConfirmation({
          eyebrow: t(options.eyebrow || 'World recipe'),
          title: t('Load {name} into Create?', { name: label }),
          description: [describe(summary, options)]
            .concat(notes.length ? [t('Notes: {notes}', { notes: notes.join(' ') })] : [])
            .concat([t('This replaces the World Brief, realm roster, tectonic intent, imported terrain and settings currently on the sheet.')])
            .join(' '),
          confirmLabel: t(options.confirmLabel || 'Load into Create'),
        });
        if (!confirmed) return null;
        busy = true;
        try {
          const applied = await apply(result.recipe, options);
          const terrainNote = result.recipe.terrain_import?.upload_id || result.recipe.terrain_import?.data_url || result.recipe.terrain_import?.source_world
            ? ` ${t('Confirm the foundation coastline in Advanced settings before generating.')}`
            : '';
          setStatus(`${t('Loaded {name}: {parts}.', { name: label, parts: applied.join(', ') })}${terrainNote}`);
          announce('completed', t('Loaded {name}', { name: label }), applied.join(', '),
            `${terrainNote.trim() || t('Nothing generates until you ask.')}${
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
            control: options.control, working: options.control ? t('Reading…') : '',
            notice: { title: t('Still reading the world recipe'),
                      detail: t('The recipe is being read and checked before it is offered to Create.') } });
        } catch (error) {
          setStatus(error.message);
          announce('failed', t('World recipe could not be opened'), error.message,
            t('The source world and your Create sheet are unchanged.'));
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
          if (!FileReaderClass) { reject(new Error(t('The browser could not read that file.'))); return; }
          const reader = new FileReaderClass();
          reader.onload = () => resolve(String(reader.result || ''));
          reader.onerror = () => reject(new Error(t('The browser could not read that file.')));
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
            notice: { title: t('Still checking the recipe'),
                      detail: t('The recipe is being checked against this build before it is offered to Create.') } });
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
          setStatus(t('That file is larger than the {size} MB a world recipe may be.',
            { size: Math.round(MAX_RECIPE_BYTES / 1024 / 1024) }));
          return null;
        }
        let raw;
        try {
          raw = JSON.parse(await readFileText(file));
        } catch (error) {
          setStatus(error.message === t('The browser could not read that file.')
            ? error.message : t('That file is not valid JSON.'));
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
        if (!response.ok) throw new Error(result.error || t('The sharing code could not be read.'));
        return result;
      }

      /* `control` is the button pressed: Advanced's own, or the Build
         step's beside the seed, which says on itself that it copied. */
      async function createCode(control = node('btn-settings-copy-code')) {
        if (busy) return null;
        busy = true;
        try {
          const recipe = hooks.collectWorldRecipe?.();
          if (!recipe) throw new Error(t('The Create sheet could not be read.'));
          const restored = candidateFor(recipe.seed, recipe.preset, recipe);
          if (restored) {
            Object.assign(recipe, restored);
            if (state.createFitSelected && !recipe.atlas) {
              const bytes = Math.round(Number(node('header-fit-memory')?.value) * 1e9);
              if (bytes > 0) Object.assign(recipe, { fit: true, fit_budget_bytes: bytes });
            }
          }
          const result = await trackWork(() => codeRequest('encode', { recipe }), {
            control, working: t('Creating code…'),
          });
          const field = node('settings-recipe-code');
          if (field) { field.value = result.code; field.focus?.(); field.select?.(); }
          let copied = false;
          try { if (clipboard?.writeText) { await clipboard.writeText(result.code); copied = true; } }
          catch (_error) { /* The selectable field remains available without clipboard access. */ }
          if (control?.id === 'btn-copy-recipe-code') sayCopied(control, copied);
          setStatus([copied ? t('Copied a sharing code for this Create sheet. Paste it into another CartoVox Create sheet.')
            : t('Created a sharing code for this Create sheet. Copy the code from the box.'),
          t('It carries the seed and inputs; results can change between generator versions.')].join(' '));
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
          setStatus(t('Paste a complete sharing code of at most {count} characters.', { count: MAX_CODE_CHARS }));
          return null;
        }
        busy = true;
        try {
          const result = await trackWork(() => codeRequest('decode', { code: value }), {
            control: options.control || node('btn-settings-load-code'), working: t('Checking code…'),
          });
          return await confirmAndApply(result, {
            label: result.summary?.world_name || t('this sharing code'),
            eyebrow: 'Recipe sharing code',
          });
        } catch (error) {
          setStatus(error.message);
          // Away from Advanced's recipe box its status line is out of
          // sight, so the reason is said where the author is.
          if (options.loud) {
            announce('failed', t('Sharing code not loaded'), error.message, t('Your Create sheet is unchanged.'));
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
        candidateFor,
        get busy() { return busy; },
      });
    }

    return { create, fileName, shapeProblems, describe, RECIPE_KIND, MAX_RECIPE_BYTES, MAX_CODE_CHARS };
  }));
