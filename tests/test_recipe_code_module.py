"""Browser sharing controls use the existing confirmed recipe apply path."""
import json

from test_world_recipe_module import RECIPE, _run


def test_create_code_collects_current_sheet_and_survives_clipboard_denial():
    result = _run("""
      const requests=[],messages=[];
      const recipe={kind:'cartovox-world-recipe',schema_version:1,seed:42,
        overrides:{relief_scale:1.6}};
      const controller=recipeModule.create({document,state,
        fetch:async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});
          return {ok:true,json:async()=>({code:'CVX1.abc.1234567890abcdef'})};},
        clipboard:{writeText:async()=>{throw new Error('denied');}},
        hooks:{collectWorldRecipe:()=>recipe},setStatus:value=>messages.push(value)});
      controller.init();controller.init();
      await node('btn-settings-copy-code').listeners.click();
      const value=node('settings-recipe-code').value;
      const active=Boolean(node('btn-settings-load-code').listeners.click);
      controller.dispose();
      process.stdout.write(JSON.stringify({requests,value,active,messages,
        removed:!node('btn-settings-load-code').listeners.click,busy:controller.busy}));
    """)
    assert result["requests"] == [{
        "url": "/api/recipe/code/encode", "body": {"recipe": {
            "kind": "cartovox-world-recipe", "schema_version": 1, "seed": 42,
            "overrides": {"relief_scale": 1.6}}}}]
    assert result["value"].startswith("CVX1.")
    assert result["active"] and result["removed"] and not result["busy"]
    assert "Copy the code from the box" in result["messages"][-1]


def test_load_code_confirms_generator_notes_and_applies_explicit_overrides():
    recipe = dict(RECIPE, memory_profile="low_memory")
    result = _run("""
      const requests=[],confirmations=[],calls=[];
      const recipe=RECIPE_VALUE;
      const controller=recipeModule.create({document,state,
        fetch:async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});
          return {ok:true,json:async()=>({recipe,problems:[],notes:['Different generator: terrain can change.'],
            summary:{seed:4471,preset:'inland_sea',override_count:1}})};},
        requestConfirmation:async options=>{confirmations.push(options);return true;},
        hooks:{syncPresetUI:value=>calls.push(['preset',value]),
          loadSettingsSchema:async value=>calls.push(['settings',value.values]),
          setSeed:value=>calls.push(['seed',value]),
          applyGenerationOptions:value=>calls.push(['options',value])}});
      controller.init();node('settings-recipe-code').value='CVX1.sample.checksum';
      await node('btn-settings-load-code').listeners.click();
      process.stdout.write(JSON.stringify({requests,confirmations,calls,busy:controller.busy}));
    """.replace("RECIPE_VALUE", json.dumps(recipe)))
    assert result["requests"] == [{"url": "/api/recipe/code/decode",
                                    "body": {"code": "CVX1.sample.checksum"}}]
    assert "Different generator" in result["confirmations"][0]["description"]
    assert result["calls"][:3] == [["preset", "inland_sea"],
                                    ["settings", {"relief_scale": 1.3}], ["seed", 4471]]
    assert result["calls"][-1][1]["memory_profile"] == "low_memory"
    assert not result["busy"]


def test_invalid_or_declined_code_never_changes_create_and_busy_blocks_duplicates():
    result = _run("""
      const requests=[],messages=[],calls=[];let resolve;
      const controller=recipeModule.create({document,state,
        fetch:(url,options)=>{requests.push(url);return new Promise(done=>{resolve=done;});},
        requestConfirmation:async()=>{calls.push('confirm');return false;},
        setStatus:value=>messages.push(value),
        hooks:{syncPresetUI:()=>calls.push('apply')}});
      await controller.importCode('');
      await controller.importCode('x'.repeat(recipeModule.MAX_CODE_CHARS+1));
      const first=controller.importCode('CVX1.complete.checksum');
      await controller.importCode('CVX1.duplicate.checksum');
      resolve({ok:false,json:async()=>({error:'The code is damaged.'})});await first;
      const second=controller.importCode('CVX1.complete.checksum');
      resolve({ok:true,json:async()=>({recipe:{kind:'cartovox-world-recipe',seed:42,preset:'balanced'},
        problems:[],notes:[],summary:{seed:42,preset:'balanced'}})});await second;
      process.stdout.write(JSON.stringify({requests,messages,calls,busy:controller.busy}));
    """)
    assert len(result["requests"]) == 2
    assert result["messages"][-1] == "The code is damaged."
    assert result["calls"] == ["confirm"]
    assert not result["busy"]
