"""The main Create surface owns a complete, non-destructive default reset."""

from app_composition_probe import run_app_section


from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


CREATE_KEYS = [
    'fantasymap.worldBrief', 'fantasymap.worldBriefTouched', 'cartovox.nationBrief',
    'cartovox.generationOptions', 'fantasymap.planetProfile', 'cartovox.settingsDraft.v1',
    'cartovox.tectonicIntent', 'cartovox.tectonicIntentDraft', 'fantasymap.candidateWorkspace',
    'cartovox.worldCanvasDraft', 'cartovox.regionChoices.v1', 'cartovox.customBiomes.v1']


def test_reset_is_visible_outside_advanced_and_covers_every_pending_input():
    html = (ROOT / 'web' / 'index.html').read_text(encoding='utf-8')
    assert html.index('id="btn-reset-create-defaults"') < html.index('id="brief-section-advanced"')
    result = run_app_section('create-settings', """
      const calls=[],prompts=[],brief={theme:'next world'};let confirmed=false;
      state.settingsValues={rain:2};state.settingsBaseline={rain:1};state.terrainImportUpload={id:'map'};
      state.savedWorlds=[{id:'keep'}];state.activeBrief=brief;elements.headerSeedInput={value:'7'};
      document.getElementById=()=>null;
      Object.setPrototypeOf(actions,new Proxy({}, {get:(_target,name)=>(...args)=>calls.push([name,...args])}));
      Object.setPrototypeOf(services,new Proxy({}, {get:(_target,name)=>new Proxy({}, {get:(_controller,method)=>(...args)=>{
        calls.push([name,method,...args]);return Promise.resolve();
      }})}));
      services.nationBriefDomain={payload:()=>({realms:[{id:'r1'}]}),clear:()=>calls.push(['nations'])};
      services.tectonicDirectorDomain={payload:()=>({id:'intent'}),clearAll:()=>calls.push(['intent'])};
      services.worldCanvasDomain={flushDraft:async()=>{calls.push(['worldCanvasDomain','flushDraft']);return true;},
        clearDraft:async()=>calls.push(['worldCanvasDomain','clearDraft'])};
      actions.requestConfirmation=options=>{prompts.push(options);return confirmed;};actions.trackWork=work=>work();
      const declined=await section.resetAllCreateInputs();const canceled=[...calls];
      confirmed=true;const reset=await section.resetAllCreateInputs();
      return {declined,reset,canceled,calls,prompts,seed:elements.headerSeedInput.value,saved:state.savedWorlds};
    """)
    assert result['declined'] is False and result['reset'] is True and result['canceled'] == []
    assert result['seed'] == '60613' and result['saved'] == [{'id': 'keep'}]
    assert result['calls'] == [
        ['worldCanvasDomain', 'flushDraft'],
        # What Undo needs, then nothing written while resetting counts as new work.
        ['createRememberedDomain', 'snapshot', CREATE_KEYS], ['createRememberedDomain', 'pause'],
        ['createGenerationControlsDomain', 'resetPreferences'], ['syncPresetUI', 'balanced'],
        ['planetClassificationDomain', 'reset'], ['applyStarterBrief', 'balanced', True],
        ['advancedSettingsDomain', 'loadSettingsSchema', {'reset': True, 'values': {}}],
        ['celestialSettingsDomain', 'syncFromState'],
        ['nations'], ['intent'],
        ['clearTerrainImport'], ['worldCanvasDomain', 'clearDraft'], ['clearDomesticationIntent'],
        ['generationRecipesDomain', 'forgetSettingsDraft'],
        ['restoreCandidateWorkspace'], ['renderSeedGrid', []],
        ['generationRecipesDomain', 'setRecipeStatus', 'All pending Create inputs returned to built-in defaults.'],
        ['renderCreateContractInputs'], ['loadCreationChecklist'], ['createRememberedDomain', 'resume']]
    for prompt in result['prompts']:
        assert 'Saved worlds and named recipes are not deleted' in prompt['description']
        assert '1 Advanced change' in prompt['description'] and '1 realm on the roster' in prompt['description']
        assert 'imported terrain' in prompt['description'] and 'tectonic intent' in prompt['description']


def test_advanced_draft_status_is_visible_and_immediate_close_is_guarded():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    recipes = (ROOT / "web" / "generation-recipes.js").read_text(
        encoding="utf-8")

    assert 'id="settings-draft-status"' in html
    assert "add(win, 'pagehide', flushSettingsDraft)" in recipes
    assert "doc.visibilityState === 'hidden'" in recipes
    assert "Recovered {count} Advanced changes" in recipes


def test_reset_clears_old_planet_before_brief_starter_and_advanced_baseline():
    result = run_app_section('create-settings', """
      let profile='glaciated';const result={};
      document.getElementById=()=>null;
      actions.requestConfirmation=async()=>true;actions.trackWork=work=>work();
      Object.setPrototypeOf(actions,new Proxy({}, {get:()=>()=>{}}));
      Object.setPrototypeOf(services,new Proxy({}, {get:()=>new Proxy({}, {get:()=>()=>{}})}));
      services.planetClassificationDomain={reset:async()=>{profile='earthlike';}};
      services.nationBriefDomain={payload:()=>({realms:[]}),clear:()=>{}};
      services.tectonicDirectorDomain={payload:()=>null,clearAll:()=>{}};
      services.worldCanvasDomain={flushDraft:async()=>true,clearDraft:async()=>true};
      actions.applyStarterBrief=()=>{result.briefCoasts=profile==='glaciated'?'fjorded':'auto';};
      services.advancedSettingsDomain={loadSettingsSchema:async()=>{
        result.baselineProfile=profile;result.baselineCoasts=result.briefCoasts;}};
      await section.resetAllCreateInputs();return result;
    """)
    assert result == {'briefCoasts': 'auto', 'baselineProfile': 'earthlike',
                      'baselineCoasts': 'auto'}


def test_reset_does_not_discard_create_inputs_when_a_drawing_cannot_save():
    result = run_app_section('create-settings', """
      const calls=[];elements.headerSeedInput={value:'7'};
      document.getElementById=()=>null;
      actions.requestConfirmation=async()=>true;
      actions.trackWork=()=>calls.push('reset began');
      services.nationBriefDomain={payload:()=>({realms:[]})};
      services.tectonicDirectorDomain={payload:()=>null};
      services.worldCanvasDomain={flushDraft:async()=>false};
      // app.js composes the recipes domain at boot; Create's status line is its.
      const status=[];services.generationRecipesDomain={setRecipeStatus:message=>status.push(message)};
      const reset=await section.resetAllCreateInputs();
      return {reset,calls,seed:elements.headerSeedInput.value,status};
    """)
    status = result.pop('status')
    assert result == {'reset': False, 'calls': [], 'seed': '7'}
    # Reset says why it did nothing, and how to get past it.
    assert len(status) == 1
    assert status[0].startswith('Create inputs were not reset')
    assert 'drawing could not be saved' in status[0] and 'Drawings & drafts' in status[0]
