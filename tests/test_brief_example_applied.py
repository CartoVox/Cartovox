"""An example description arrives with its own suggestions applied.

"Use an example" then Search candidates used to ask the author to apply
suggestions for words the example itself wrote (web/world-brief.js
``useExample``). A suggestion that would replace a value set by hand still
waits for the author.
"""
import shutil

import pytest

from test_world_recipe_module import _run

pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node is required')


def test_an_example_description_applies_its_own_suggestions():
    result = _run("""
      state.briefStarters=[{id:'balanced',example_thesis:'A dry continent with a great desert.'}];
      const applied=[];
      const cues=()=>[
        {kind:'setting',field:'settings.desert',value:{desert:1},label:'Desert',
         agrees:applied.some(row=>row.desert===1)},
        {kind:'setting',field:'settings.rain',value:{rain:2},label:'Rain',
         agrees:false,overrides:true}];
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>({cues:cues()})}),
        applySettings:async values=>{applied.push(values);return Object.keys(values);}});
      controller.init();
      await controller.useExample();
      await controller.readThesis();
      const thesis=node('brief-thesis').value;
      const left=controller.unappliedCues().map(cue=>cue.field);
      const open=(await controller.pendingSuggestions({all:true})).map(cue=>cue.field);
      controller.dispose();
      process.stdout.write(JSON.stringify({thesis,applied,left,open}));
    """)
    assert result["thesis"] == "A dry continent with a great desert."
    assert result["applied"] == [{"desert": 1}]
    assert result["left"] == [], "a search straight after the example asks nothing"
    assert result["open"] == ["settings.rain"], "a hand-set value is not replaced"
