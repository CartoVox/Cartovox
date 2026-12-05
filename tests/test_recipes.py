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


class RecipeApplicationTests(unittest.TestCase):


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


if __name__ == "__main__":
    unittest.main()
