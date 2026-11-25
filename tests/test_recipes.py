"""Saving a tuned configuration, and not losing one by accident.

Advanced Settings has 288 inputs. Until now the only way to keep a combination
was to generate a world with it: half an hour of tuning preserved by a
one-minute simulation, or not at all. A tester found the gap by looking for
Save beside Load and not finding it.

What they *would* have found is the sharper half of this. "Load from preset"
loaded nothing — it discarded every override and re-read the selected preset,
which is exactly what "Clear overrides" beside it already did. Two identical
buttons, one named as though it restored something, sitting where an author
goes looking for Save. It is gone, and the surviving destructive action asks
first and says how much there is to lose.
"""

from app_composition_probe import run_app_section


import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
RECIPES = (ROOT / "web" / "generation-recipes.js").read_text(
    encoding="utf-8")
ADVANCED_SETTINGS = (ROOT / "web" / "advanced-settings.js").read_text(
    encoding="utf-8")
WORLD_DASHBOARD = (ROOT / "web" / "world-dashboard.js").read_text(
    encoding="utf-8")
CREATE_PRESETS = (ROOT / "web" / "create-presets.js").read_text(
    encoding="utf-8")
GENERATION_RUNNER = (ROOT / "web" / "generation-runner.js").read_text(
    encoding="utf-8")
WORLD_BRIEF = (ROOT / "web" / "world-brief.js").read_text(encoding="utf-8")


def _fn(name, end="\n}"):
    """One function's body, comments stripped.

    Assertions about what code must *not* contain kept matching the comment
    explaining the very rule being asserted.
    """
    source = next(source for source in (RECIPES, ADVANCED_SETTINGS, APP)
                  if f"function {name}" in source)
    match = re.search(
        rf"^[ \t]*(?:async\s+)?function\s+{re.escape(name)}\s*\(",
        source, re.M)
    if not match:
        raise AssertionError(f"function {name} is missing")
    following = re.search(
        r"^[ \t]*(?:async\s+)?function\s+[A-Za-z_$][\w$]*\s*\(",
        source[match.end():], re.M)
    stop = match.end() + following.start() if following else len(source)
    body = source[match.start():stop]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return re.sub(r"//[^\n]*", "", body)


def _generation_start():
    body = GENERATION_RUNNER[
        GENERATION_RUNNER.index("async function start"):
        GENERATION_RUNNER.index("function poll")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return re.sub(r"//[^\n]*", "", body)


def _preset_fn(name, next_name):
    body = CREATE_PRESETS[
        CREATE_PRESETS.index(f"function {name}"):
        CREATE_PRESETS.index(f"function {next_name}")]
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    return re.sub(r"//[^\n]*", "", body)


def _markup():
    """index.html without HTML comments.

    Prose explaining a removed control is not the control. Asserting on the
    raw file kept matching the comment that records why it went.
    """
    return re.sub(r"<!--.*?-->", "", INDEX, flags=re.S)


class DestructiveSettingsActionTests(unittest.TestCase):
    def test_the_misleading_duplicate_is_gone(self):
        markup = _markup()
        self.assertNotIn('id="btn-settings-preset"', markup)
        self.assertNotIn("Load from preset", markup)
        self.assertNotIn("btn-settings-preset", APP)
        # The comment recording why it went is expected to survive.
        self.assertIn("Load from preset", INDEX)

    def test_clearing_overrides_asks_first_and_names_the_cost(self):
        result = run_app_section('startup', """
          let ready,click,confirmed=false;const calls=[],prompts=[];let overrides={a:2,b:3};
          const button={addEventListener:(_event,callback)=>click=callback};
          document.addEventListener=(_event,callback)=>ready=callback;
          document.getElementById=id=>id==='btn-settings-reset'?button:null;
          state.settingsBaseline={a:1,b:1};state.settingsValues={...overrides};
          actions.collectSettingsOverrides=()=>overrides;
          actions.requestConfirmation=options=>{prompts.push(options);return confirmed;};
          actions.clearTerrainImport=()=>calls.push('clear');actions.renderSettings=()=>calls.push('render');
          actions.setRecipeStatus=status=>calls.push(status);
          services.advancedSettingsDomain={noteChange:label=>calls.push(label)};
          section.installAdvancedSettingsActions();ready();await click();const canceled=[...calls];
          confirmed=true;await click();const accepted=[...calls];calls.length=0;overrides={};await click();
          return {prompts,canceled,accepted,empty:calls,values:state.settingsValues};
        """)
        self.assertEqual(result['canceled'], [])
        self.assertEqual(result['accepted'], ['returning to the starting values', 'clear', 'render', 'Back to the starting values.'])
        self.assertEqual(result['empty'], ['returning to the starting values', 'clear', 'render', ''])
        self.assertEqual(result['values'], {'a': 1, 'b': 1})
        self.assertEqual(len(result['prompts']), 2)
        for prompt in result['prompts']:
            self.assertEqual(prompt['title'], 'Discard 2 changed settings?')
            self.assertIn('Save these as a recipe first', prompt['description'])

    def test_the_side_actions_offer_save_where_load_used_to_be(self):
        # Advanced settings in Describe: Save leads the Recipes group's
        # actions; Clear overrides stands with Undo and Redo at its head.
        markup = _markup()
        actions = markup[markup.index('<div class="advanced-recipe-actions">'):]
        actions = actions[:actions.index("</div>")]
        self.assertIn('id="btn-settings-save-recipe"', actions)
        self.assertIn("Save as recipe", actions)
        head = markup[markup.index('<div class="advanced-head-tools"'):]
        head = head[:head.index("</div>")]
        self.assertIn('id="btn-settings-reset"', head)


class RecipeStoreTests(unittest.TestCase):
    def test_a_recipe_stores_the_overrides_not_the_whole_configuration(self):
        # 336 fields of which almost none were chosen would be a snapshot, not
        # a recipe, and it would stop matching the moment a preset moved.
        block = _fn("saveCurrentRecipe", "\n}")
        self.assertIn("collectSettingsOverrides()", block)
        self.assertIn("preset,", block)
        self.assertIn("overrides,", block)
        self.assertNotIn("settingsValues", block)

    def test_a_corrupt_or_hostile_store_costs_recipes_not_the_session(self):
        block = _fn("readRecipes", "\n}")
        self.assertIn("Array.isArray(saved)", block)
        self.assertIn("catch (_error)", block)
        self.assertIn("return []", block)
        # Every field is re-derived rather than trusted as-is.
        self.assertIn("cleanRecipeName(entry.name)", block)
        # Capping lives in orderRecipes now, which both readers and writers use.
        self.assertIn("orderRecipes(clean)", block)

    def test_names_are_bounded_plain_text(self):
        block = _fn("cleanRecipeName", "\n}")
        self.assertIn("MAX_RECIPE_NAME", block)
        self.assertIn(".trim()", block)
        self.assertIn(".slice(0, MAX_RECIPE_NAME)", block)

    def test_a_recipe_name_never_becomes_markup(self):
        # The name came from a person, and it is rendered into a <select>.
        block = _preset_fn("renderOptions", "renderPills")
        self.assertIn("option.textContent = recipe.name", block)
        self.assertNotIn("innerHTML", block)

    def test_saving_the_same_name_twice_replaces_rather_than_duplicates(self):
        block = _fn("saveCurrentRecipe", "\n}")
        self.assertIn("recipe.name === name", block)
        self.assertIn("recipes[existing] = record", block)


class RecipeApplicationTests(unittest.TestCase):
    def test_the_picker_value_is_resolved_before_the_server_is_asked(self):
        """A recipe id is not a preset, and /api/config does not say so.

        Shipped broken: with a recipe selected, the id went to the server
        verbatim, no such preset existed, and the answer was Balanced. So
        loading a recipe and then merely leaving the tab and coming back
        replaced the sheet with Balanced defaults and dropped every override
        — while `state.activePreset` still named the recipe's real preset.
        Caught by driving the running app, not by the suite.
        """
        block = _fn("loadSettingsSchema", "\n}")
        self.assertIn("readRecipes().find(entry => entry.id === selected)",
                      block)
        self.assertIn("recipe ? recipe.preset : selected", block)
        # And the resolved value is what is sent, with the brief and the
        # planet the starting values are composed from.
        request = block[block.index("const request = {"):]
        self.assertIn("preset,", request[:120])
        self.assertIn("body: JSON.stringify(request)",
                      block[block.index("fetch('/api/config'"):][:200])

    def test_the_schema_loads_under_the_real_preset_not_the_recipe_id(self):
        # `loadSettingsSchema` reads the preset back off the picker, and an
        # unknown id silently resolves to Balanced on the server. The select
        # must still name the preset while the schema loads.
        block = _fn("applyRecipe", "\n}")
        load = block.index("await loadSettingsSchema")
        point = block.index("headerPresetSelect.value = recipe.id")
        self.assertLess(load, point,
                        "the picker was pointed at the recipe id before the "
                        "schema loaded, so the wrong preset would be fetched")
        self.assertLess(block.index("syncPresetUI(recipe.preset)"), load)

    def test_a_partly_applied_recipe_says_so(self):
        # A field can be retired between CartoVox versions; `loadSettingsSchema`
        # drops unknown keys. Reporting "loaded" regardless would be a lie.
        block = _fn("applyRecipe", "\n}")
        self.assertIn("applied === asked", block)
        self.assertIn("no longer part of CartoVox", block)

    def test_choosing_a_recipe_does_not_go_down_the_preset_path(self):
        """A recipe is applied by its own controller and returns before the
        preset path. It still has to repaint the two places that name what
        the sheet is working from, because that controller does not come back
        through sync."""
        handler = _preset_fn("chooseSelect", "init")
        self.assertIn("context.applyRecipe?.(select.value)", handler)
        branch = handler[handler.index("if (appliedRecipe) {"):]
        branch = branch[:branch.index("sync(select.value)")]
        self.assertIn("return true;", branch)
        self.assertIn("renderComposedName()", branch)
        self.assertIn("context.renderContract?.()", branch)
        # Nothing from the preset path may run before that return.
        for forbidden in ("applyStarterBrief", "loadSettingsSchema",
                          "setRecipeStatus"):
            self.assertNotIn(forbidden, branch)

    def test_deleting_a_recipe_keeps_the_settings_on_the_sheet(self):
        result = run_app_section('startup', """
          let ready,click,confirmed=false;const prompts=[],recipe={id:'r1',name:'Coast',preset:'balanced'};
          let recipes=[recipe,{id:'r2'}],writes=0;const values={rain:3};state.settingsValues=values;
          const button={addEventListener:(_event,callback)=>click=callback};
          document.addEventListener=(_event,callback)=>ready=callback;
          document.getElementById=id=>id==='btn-settings-delete-recipe'?button:null;
          Object.setPrototypeOf(actions,new Proxy({}, {get:()=>()=>{}}));
          actions.currentRecipe=()=>recipe;actions.readRecipes=()=>recipes;
          actions.writeRecipes=next=>{recipes=next;writes++;};
          actions.requestConfirmation=options=>{prompts.push(options);return confirmed;};
          section.installAdvancedSettingsActions();ready();await click();const canceled={writes,count:recipes.length};
          confirmed=true;await click();return {prompts,canceled,writes,recipes,same:state.settingsValues===values,values};
        """)
        self.assertEqual(result['canceled'], {'writes': 0, 'count': 2})
        self.assertEqual(result['writes'], 1)
        self.assertEqual(result['recipes'], [{'id': 'r2'}])
        self.assertTrue(result['same'])
        self.assertEqual(result['values'], {'rain': 3})
        for prompt in result['prompts']:
            self.assertIn('The settings stay on the sheet', prompt['description'])


class RecipeTransferTests(unittest.TestCase):
    """Import follows the custom-theme discipline: data in, confirmed, then applied."""

    def test_an_import_is_bounded_and_parsed_as_data(self):
        block = _fn("validateRecipe", "\n}")
        self.assertIn("MAX_RECIPE_BYTES", block)
        self.assertIn("JSON.parse(raw)", block)
        self.assertIn("catch (_error)", block)
        self.assertIn("not valid JSON", block)
        # A hostile file is an input, not an exception.
        self.assertNotIn("throw ", block)

    def test_only_real_setting_names_survive_an_import(self):
        # `__proto__`, `constructor.prototype`, `../../etc/passwd` and
        # `n_cratons; DROP` are all rejected by one shape rule rather than by
        # a blocklist that has to anticipate them.
        block = _fn("validateRecipe", "\n}")
        self.assertIn("/^[a-z][a-z0-9_]*$/.test(field)", block)
        self.assertIn("is not a setting name", block)
        # And a value has to be something a form control could hold.
        self.assertIn("typeof value === 'object'", block)

    def test_an_unknown_preset_falls_back_and_says_so(self):
        block = _fn("validateRecipe", "\n}")
        self.assertIn("presets.has(preset)", block)
        self.assertIn("is not one this CartoVox has", block)

    def test_choosing_a_file_never_changes_the_sheet_on_its_own(self):
        result = run_app_section('startup', """
          let ready,change,reader;const calls=[];
          const picker={addEventListener:(_event,callback)=>change=callback};
          document.addEventListener=(_event,callback)=>ready=callback;
          document.getElementById=id=>id==='settings-recipe-file'?picker:null;
          global.FileReader=class{constructor(){reader=this;}readAsText(file){calls.push(['read',file.name]);}};
          services.generationRecipesDomain={maxRecipeBytes:1000,importRecipeText:(...args)=>calls.push(['import',...args])};
          section.installAdvancedSettingsActions();ready();const target={files:[{name:'coast.json',size:30}],value:'chosen'};
          change({target});const before=[...calls];reader.result='{"name":"Coast"}';await reader.onload();
          return {before,calls,reset:target.value};
        """)
        self.assertEqual(result, {'before': [['read', 'coast.json']], 'reset': '',
            'calls': [['read', 'coast.json'], ['import', '{"name":"Coast"}', 'coast.json']]})
        router = _fn("importRecipeText", "\n}")
        self.assertIn("JSON.parse(String(text))", router)
        self.assertIn("raw.kind === WORLD_RECIPE_KIND", router)
        self.assertLess(router.index("importWorldRecipeRaw(raw"),
                        router.index("importSettingsRecipe(raw)"))
        # A settings-only file: confirmation before anything is written or
        # applied.
        settings = _fn("importSettingsRecipe", "\n}")
        confirm = settings.index("requestConfirmation")
        self.assertLess(confirm, settings.index("writeRecipes"))
        self.assertLess(confirm, settings.index("applyRecipe"))
        # A world recipe: the world-recipe importer validates and confirms
        # before the list is touched.
        world = _fn("importWorldRecipeRaw", "\n}")
        self.assertLess(world.index("importWorldRecipe(raw"),
                        world.index("writeRecipes"))
        self.assertIn("if (!result?.recipe) return null;", world)

    def test_an_export_carries_the_recipe_and_nothing_else(self):
        # One file format everywhere: the world recipe. Its fields are the
        # generation's inputs and nothing derived — no worlds, no paths.
        block = _fn("exportCurrentRecipe", "\n}")
        self.assertIn("worldFromRecord(recipe)", block)
        self.assertIn(".atlas-recipe.json", block)
        payload = _fn("worldFromRecord", "\n}")
        payload = payload[payload.index("return {"):]
        self.assertEqual(
            sorted(re.findall(r"^\s*(\w+):", payload, re.M)),
            ["atlas", "atlas_options", "brief", "kind", "memory_profile", "nation_brief", "notes",
             "overrides", "preset", "schema_version", "seed", "tectonic_intent",
             "terrain_import", "tier", "variation_choices", "world_name"])
        self.assertNotIn("settingsValues", payload)
        self.assertNotIn("out_dir", payload)

    def test_transfer_out_is_offered_only_for_the_authors_own_recipes(self):
        block = _fn("syncRecipeControls", "\n}")
        self.assertIn("btn-settings-export-recipe", block)
        self.assertIn("btn-settings-delete-recipe", block)
        self.assertIn("currentRecipe()", block)
        styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        # `.btn` sets display; the reset layer keeps a hidden button hidden.
        self.assertIn("[hidden] { display: none !important; }", styles)


class ReuseWorldRecipeTests(unittest.TestCase):
    def test_the_world_panel_offers_it(self):
        self.assertIn('data-ui-action="reuse-world-recipe"', WORLD_DASHBOARD)
        calls = run_app_section('shell', """
          let click;const calls=[];document.addEventListener=(event,handler)=>{if(event==='click')click=handler;};
          actions.reuseWorldRecipe=()=>calls.push('reuse');section.setupDelegatedActions();
          const control={tagName:'BUTTON',dataset:{uiAction:'reuse-world-recipe'},hasAttribute:()=>false};
          click({target:{closest:()=>control},preventDefault(){}});return calls;
        """)
        self.assertEqual(calls, ['reuse'])

    def test_the_seed_is_not_carried_over(self):
        # "Another world like this one" means the same recipe, not the same
        # world. Copying the seed would rebuild the one they already have.
        block = WORLD_DASHBOARD[
            WORLD_DASHBOARD.index("async function reuseRecipe"):]
        block = block[:block.index("function renderFinding")]
        self.assertIn("row.field !== 'seed'", block)
        self.assertIn("seed is not copied", block)

    def test_it_goes_through_the_same_path_as_a_saved_recipe(self):
        block = WORLD_DASHBOARD[
            WORLD_DASHBOARD.index("async function reuseRecipe"):]
        block = block[:block.index("function renderFinding")]
        self.assertIn("context.applyRecipe?.(record.id)", block)
        self.assertIn("context.switchTab?.('explorer')", block)
        self.assertIn("requestConfirmation", block)

    def test_a_full_recipe_list_still_loads_the_settings(self):
        # Running out of saved slots must not mean the action does nothing.
        block = WORLD_DASHBOARD[
            WORLD_DASHBOARD.index("async function reuseRecipe"):]
        block = block[:block.index("function renderFinding")]
        self.assertIn("context.authoredRecipes?.()", block)
        self.assertIn("context.maxRecipes?.()", block)
        self.assertIn("context.loadSettingsSchema?.({ reset: true, values: overrides })",
                      block)
        # The message is split across a template/string concatenation.
        joined = re.sub(r"[`']\s*\n\s*\+\s*[`']", "", block)
        self.assertIn("were not saved as a recipe", joined)


class GenerationMemoryTests(unittest.TestCase):
    """The settings behind a run, kept without the author predicting it.

    A tester generated from the Advanced Settings page, did not like the
    result, and went back to change one thing — and found the sheet at
    defaults. That was not user error: generating opens the new world, and
    opening a world resets the sheet to that world's own configuration. The
    tuning was discarded as a side effect of using it.
    """

    def test_every_run_keeps_its_settings(self):
        block = _generation_start()
        self.assertIn("rememberGenerationRecipe?.(preset, worldName)", block)

    def test_it_is_kept_before_the_request_not_after_it(self):
        # A cancelled or failed run cost exactly the same tuning as one that
        # finished, so waiting for success would miss the worst cases.
        block = _generation_start()
        self.assertLess(block.index("rememberGenerationRecipe?.(preset, worldName)"),
                        block.index("request('/api/generate'"))

    def test_a_run_on_preset_defaults_is_not_remembered(self):
        # There is nothing to recover: the sheet already comes back as it was.
        block = _fn("rememberGenerationRecipe", "\n}")
        self.assertIn("if (!Object.keys(overrides).length) return null;", block)

    def test_the_reserved_slot_does_not_cost_the_author_a_recipe(self):
        store = _fn("orderRecipes", "\n}")
        self.assertIn("entry.id === AUTO_RECIPE_ID", store)
        self.assertIn("slice(0, 1)", store)
        self.assertIn("entry.id !== AUTO_RECIPE_ID", store)
        # Every cap the author can hit counts only their own recipes.
        self.assertIn("authoredRecipes().length >= MAX_RECIPES",
                      _fn("saveCurrentRecipe", "\n}"))

    def test_the_reserved_slot_cannot_capture_an_authored_recipe(self):
        # Saving under the same name replaces by name. If that could match the
        # auto record, the next run would overwrite work the author named.
        block = _fn("saveCurrentRecipe", "\n}")
        self.assertIn("recipe.id !== AUTO_RECIPE_ID", block)

    def test_the_planet_row_stays_out_of_the_remembered_recipe(self):
        # Planet overrides ride on top of a recipe; freezing them into one
        # would turn a planet choice into settings that then outrank it.
        block = _fn("rememberGenerationRecipe", "\n}")
        self.assertIn("collectSettingsOverrides()", block)
        self.assertNotIn("planetOverrides", block)


class PresetChangeGuardTests(unittest.TestCase):
    def test_changing_shape_asks_before_discarding(self):
        block = _fn("confirmPresetChange", "\n}")
        self.assertIn("requestConfirmation", block)
        self.assertIn("Discard {count} changed settings?", block)
        self.assertIn("Save as recipe", block)

    def test_it_stays_quiet_when_there_is_nothing_to_lose(self):
        block = _fn("confirmPresetChange", "\n}")
        self.assertIn("if (!count) return true;", block)
        # And when the sheet is already saved: warning about safe work is how
        # a dialog becomes one people dismiss unread.
        self.assertIn("overridesAreSaved(", block)

    def test_saved_means_this_exact_sheet_not_merely_some_recipe(self):
        block = _fn("overridesAreSaved", "\n}")
        self.assertIn("recipe.preset === preset", block)
        self.assertIn("Object.keys(recipe.overrides).length === keys.length",
                      block)
        self.assertIn("keys.every(", block)

    def test_both_ways_of_changing_shape_are_guarded(self):
        pills = _preset_fn("choosePill", "rememberSelection")
        self.assertIn("await confirmPresetChange(", pills)
        handler = _preset_fn("chooseSelect", "init")
        self.assertIn("await confirmPresetChange(", handler)
        # The guard runs before the recipe path, which replaces the sheet too.
        self.assertLess(handler.index("confirmPresetChange"),
                        handler.index("applyRecipe"))

    def test_cancelling_puts_the_picker_back(self):
        # Without this the sheet keeps the old preset while the picker shows
        # the new one, which is a lie the next generation would act on.
        handler = _preset_fn("chooseSelect", "init")
        self.assertIn("select.value = selectionBeforeChange", handler)
        self.assertIn("listen(elements.headerPresetSelect, 'focus'", CREATE_PRESETS)

    def test_rebuilding_the_list_does_not_move_the_selection(self):
        block = _preset_fn("renderOptions", "renderPills")
        self.assertIn("const selected = select.value", block)
        self.assertIn("restoreSelection(select, selected)", block)
        self.assertIn("if (recipes.length)", block)


class SettingsDraftTests(unittest.TestCase):
    """The sheet as it stood, across a reload.

    `state.settingsValues` was memory only. A refresh, a crash or a desktop
    restart put an author back at preset defaults with nothing to recover
    from — the same loss as generating, arriving by a different door.
    """

    def test_the_draft_is_restored_after_the_prior_world_not_before(self):
        calls = run_app_section('startup', """
          const listeners={},calls=[];let finishOpen;
          document.addEventListener=(event,callback)=>listeners[event]=callback;
          document.getElementById=()=>null;window.dispatchEvent=event=>calls.push(['event',event.type]);
          global.location={search:'',pathname:'/',hash:''};
          global.localStorage={getItem:()=> 'saved'};
          state.savedWorlds=[{id:'saved',ready:true}];state.candidateWorlds=[];
          Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{
            calls.push([name,...args]);return Promise.resolve();
          }}));
          Object.setPrototypeOf(services,new Proxy({}, {get:()=>({init(){}})}));
          // Opening a world loads Create's sheet first, as the world group does.
          const registered=[];let sheetLoaded=false;
          window.requestAnimationFrame=callback=>callback();window.setTimeout=callback=>callback();
          services.workspaceAssets={register:(group,boot)=>group==='brief'&&registered.push(boot),
            ready:async()=>{},isLoaded:group=>group==='brief'&&sheetLoaded,
            ensure:async group=>{if(group!=='brief'||sheetLoaded)return;
              for(const boot of registered)await boot();sheetLoaded=true;}};
          actions.loadWorldIntoStudio=async(id,options)=>{
            calls.push(['open',id,options]);await services.workspaceAssets.ensure('brief');
            return new Promise(resolve=>finishOpen=()=>{calls.push(['opened']);resolve();});
          };
          section.installWorkspaceBoot();const boot=listeners.DOMContentLoaded();
          while(!finishOpen)await new Promise(resolve=>setImmediate(resolve));
          const before=calls.some(call=>call[0]==='restoreSettingsDraft');finishOpen();await boot;
          return {calls,before};
        """)
        self.assertFalse(calls['before'])
        names = [call[0] for call in calls['calls']]
        self.assertLess(names.index('opened'), names.index('restoreSettingsDraft'))
        self.assertLess(names.index('restoreSettingsDraft'), names.index('event'))
        self.assertEqual(names.count('restoreSettingsDraft'), 1)
        # The launch reopen is quiet until the author chooses it (bff8586a7).
        self.assertIn(['open', 'saved', {'restoreTab': False, 'fresh': True, 'quiet': True}],
                      calls['calls'])

    def test_without_a_prior_world_the_sheet_restores_the_draft_as_it_loads(self):
        # Create's sheet loads after the Library has painted; the draft is
        # restored once, by the sheet, before the app says it is ready.
        calls = run_app_section('startup', """
          const listeners={},calls=[];
          document.addEventListener=(event,callback)=>listeners[event]=callback;
          document.getElementById=()=>null;window.dispatchEvent=event=>calls.push(['event',event.type]);
          global.location={search:'',pathname:'/',hash:''};
          global.localStorage={getItem:()=>null};
          state.savedWorlds=[];state.candidateWorlds=[];
          Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>{
            calls.push([name,...args]);return Promise.resolve();
          }}));
          Object.setPrototypeOf(services,new Proxy({}, {get:()=>({init(){}})}));
          const registered=[];let sheetLoaded=false;
          window.requestAnimationFrame=callback=>callback();window.setTimeout=callback=>callback();
          services.workspaceAssets={register:(group,boot)=>group==='brief'&&registered.push(boot),
            ready:async()=>{},isLoaded:group=>group==='brief'&&sheetLoaded,
            ensure:async group=>{if(group!=='brief'||sheetLoaded)return;
              calls.push(['sheet']);for(const boot of registered)await boot();sheetLoaded=true;}};
          section.installWorkspaceBoot();await listeners.DOMContentLoaded();
          return calls;
        """)
        names = [call[0] for call in calls]
        self.assertLess(names.index('loadArchive'), names.index('sheet'))
        self.assertLess(names.index('sheet'), names.index('restoreSettingsDraft'))
        self.assertLess(names.index('restoreSettingsDraft'), names.index('event'))
        self.assertEqual(names.count('restoreSettingsDraft'), 1)

    def test_nothing_is_written_before_boot_has_had_its_say(self):
        # The empty sheet on screen during boot is not the author's answer
        # about what they want kept, and must not overwrite the draft.
        self.assertIn("if (!settingsDraftReady) return;",
                      _fn("writeSettingsDraft", "\n}"))
        self.assertIn("settingsDraftReady = true",
                      _fn("restoreSettingsDraft", "\n}"))

    def test_only_fields_the_sheet_publishes_are_kept(self):
        # collectSettingsOverrides also carries the brief's domestication
        # flag, which is not a setting and is dropped on the way back in —
        # leaving a draft that never restores whole.
        block = _fn("writeSettingsDraft", "\n}")
        self.assertIn("state.settingsBaseline?.[key] !== undefined", block)

    def test_an_empty_sheet_clears_the_draft_rather_than_storing_nothing(self):
        block = _fn("writeSettingsDraft", "\n}")
        self.assertIn("storage.removeItem?.(SETTINGS_DRAFT_KEY)", block)

    def test_a_corrupt_draft_costs_the_draft_not_the_session(self):
        block = _fn("readSettingsDraft", "\n}")
        self.assertIn("catch (_error)", block)
        self.assertIn("return null", block)
        self.assertIn("Array.isArray(overrides)", block)

    def test_a_draft_whose_preset_is_gone_is_discarded_not_reinterpreted(self):
        # The same numbers under a different shape is a different sheet.
        block = _fn("restoreSettingsDraft", "\n}")
        self.assertIn("presets.has(draft.preset)", block)
        self.assertIn("forgetSettingsDraft()", block)

    def test_the_picker_selection_is_restored_after_the_schema_loads(self):
        # loadSettingsSchema reads the preset back off the select, and a
        # recipe id there resolves to Balanced on the server.
        block = _fn("restoreSettingsDraft", "\n}")
        self.assertLess(block.index("await loadSettingsSchema"),
                        block.index("headerPresetSelect.value = recipe.id"))

    def test_writing_is_debounced(self):
        # A range drag fires a change per pixel; the draft only has to
        # survive a reload.
        block = _fn("queueSettingsDraft", "\n}")
        self.assertIn("cancel(settingsDraftTimer)", block)
        self.assertIn("schedule(writeSettingsDraft", block)

    def test_a_restored_draft_is_visible_from_create(self):
        # Invisible state that changes what Generate does is the hazard this
        # feature would otherwise introduce.
        block = _fn("updateOverrideCount", "\n}")
        self.assertIn("advanced-settings-count", block)
        self.assertIn("queueSettingsDraft()", block)
        self.assertIn('id="advanced-settings-count"', _markup())


class GenerationFinishNoteTests(unittest.TestCase):
    def test_the_finish_state_names_the_saved_recipe(self):
        block = _fn("setGenerationRecipeNote", "\n}")
        self.assertIn("Not what you wanted?", block)
        self.assertIn("record.name", block)
        # textContent, not innerHTML: a recipe name came from a person.
        self.assertIn("text.textContent =", block)
        self.assertNotIn("innerHTML", block)

    def test_it_is_shown_only_when_a_recipe_was_actually_kept(self):
        block = _fn("setGenerationRecipeNote", "\n}")
        self.assertIn("if (!record) {", block)
        self.assertIn("host.classList.add('hidden')", block)
        # A run on preset defaults remembers nothing to point at.
        self.assertIn("return null", _fn("rememberGenerationRecipe", "\n}"))

    def test_a_new_run_clears_the_previous_note(self):
        block = _generation_start()
        self.assertIn("setGenerationRecipeNote?.(null)", block)

    def test_the_way_back_goes_through_the_recipe_path(self):
        block = _fn("adjustGeneratedRecipe", "\n}")
        self.assertIn("AUTO_RECIPE_ID", block)
        self.assertIn("await openAdvancedSettings()", block)
        self.assertIn("await applyRecipe(record.id)", block)
        # And closes the modal it was clicked from.
        self.assertIn("generationModal?.classList.add('hidden')", block)

    def test_the_control_exists_and_is_wired(self):
        markup = _markup()
        self.assertIn('id="btn-generation-adjust"', markup)
        self.assertIn('id="generation-recipe-note"', markup)
        self.assertIn("hidden", markup[markup.index('id="generation-recipe-note"'):
                                       markup.index('id="generation-recipe-text"')])
        self.assertIn("btn-generation-adjust", WORLD_BRIEF)


if __name__ == "__main__":
    unittest.main()
