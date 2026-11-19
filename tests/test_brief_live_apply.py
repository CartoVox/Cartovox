"""The description's words apply as they are typed (world-brief.js liveApply).

Every suggestion the reading makes that would not replace the author's own
value is applied as soon as it is read and shown as a chip; deleting the
words, or the chip's x, takes it back. A suggestion that would replace a
value the author set by hand waits for them, and so does a new land shape
while Advanced holds changes of their own.
"""
import shutil

import pytest

from test_world_recipe_module import _run

pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node is required')

SETUP = """
  let cues=[{kind:'brief',field:'geology.age',value:'young',control:'brief-geology-age',
    label:'young, violent geology',evidence:'volcanic',clause:'volcanic isles',agrees:false}];
  node('brief-geology-age').value='old';
  node('brief-thesis').value='volcanic isles';
  // The reading says a cue agrees when its control already holds it.
  const reading=()=>({cues:cues.map(cue=>({...cue,
    agrees:cue.control?node(cue.control).value===cue.value:false,
    dismissed:(state.activeBrief?.dismissed||[]).some(row=>row.field===cue.field)}))});
"""


def test_a_word_applies_when_read_and_goes_back_when_deleted():
    result = _run(SETUP + """
      const controller=briefModule.create({document,state,storage,...timing,liveApply:true,
        fetch:async()=>({ok:true,json:async()=>reading()})});
      controller.init();await controller.readThesis();
      const applied=node('brief-geology-age').value;
      await controller.readThesis();
      const chip=node('brief-thesis-reading').innerHTML.includes('thesis-chip is-applied');
      const live=controller.liveApplied().map(cue=>cue.field);
      // The author deletes the word: its change goes back.
      cues=[];await controller.readThesis();
      const back=node('brief-geology-age').value;
      controller.dispose();
      process.stdout.write(JSON.stringify({applied,chip,live,back,
        touched:controller.state().touched}));
    """)
    assert result['applied'] == 'young'
    assert result['chip'] is True and result['live'] == ['geology.age']
    assert result['back'] == 'old'
    # A word applied as it was typed is the description's, not a hand-set value.
    assert 'brief-geology-age' not in result['touched']


def test_a_continent_count_stays_applied_when_the_reader_reports_the_existing_rule():
    result = _run("""
      const rule='about 30 major continents';
      node('brief-thesis').value='30 continents';
      let present=true;
      const controller=briefModule.create({document,state,storage,...timing,liveApply:true,
        fetch:async()=>({ok:true,json:async()=>{
          const agrees=node('brief-must-have').value===rule;
          return {cues:present?[{kind:'brief',field:'must_have.continent_count',value:'30',
            label:rule,rule,evidence:'30 continents',agrees,replace_rules:agrees?[rule]:[]}]:[]};
        }})});
      controller.init();
      const readings=[];
      for(let i=0;i<4;i++){
        await controller.readThesis();
        readings.push(node('brief-must-have').value);
      }
      present=false;
      await controller.readThesis();
      const removed=node('brief-must-have').value;
      controller.dispose();
      process.stdout.write(JSON.stringify({readings,removed}));
    """)
    assert result == {'readings': ['about 30 major continents'] * 4, 'removed': ''}


def test_the_chip_x_takes_the_word_back_and_keeps_it_dismissed():
    result = _run(SETUP + """
      const controller=briefModule.create({document,state,storage,...timing,liveApply:true,
        fetch:async()=>({ok:true,json:async()=>reading()})});
      controller.init();await controller.readThesis();await controller.readThesis();
      await controller.removeLive(state.briefReading.cues[0]);
      await controller.readThesis();
      const value=node('brief-geology-age').value;
      const dismissed=(state.activeBrief?.dismissed||[]).map(row=>row.field);
      const markup=node('brief-thesis-reading').innerHTML;
      controller.dispose();
      process.stdout.write(JSON.stringify({value,dismissed,
        struck:markup.includes('thesis-chip is-dismissed')}));
    """)
    assert result == {'value': 'old', 'dismissed': ['geology.age'], 'struck': True}


def test_a_word_that_would_replace_a_hand_set_value_waits():
    result = _run(SETUP + """
      cues[0].overrides={by:'brief',current:'Old'};
      const controller=briefModule.create({document,state,storage,...timing,liveApply:true,
        fetch:async()=>({ok:true,json:async()=>reading()})});
      controller.init();await controller.readThesis();
      const value=node('brief-geology-age').value;
      const waiting=node('brief-thesis-reading').innerHTML.includes('thesis-chip is-waiting');
      controller.dispose();
      process.stdout.write(JSON.stringify({value,waiting}));
    """)
    assert result == {'value': 'old', 'waiting': True}


def test_a_land_shape_waits_while_advanced_holds_the_authors_changes():
    result = _run("""
      node('brief-thesis').value='an inland sea';
      const shapes=[];
      const controller=briefModule.create({document,state,storage,...timing,liveApply:true,
        settingsOverrides:()=>({relief_scale:1.3}),
        applyArchetype:async(value,options)=>{shapes.push([value,options]);state.activePreset=value;return true;},
        fetch:async()=>({ok:true,json:async()=>({cues:[{kind:'brief',field:'topology.archetype',
          value:'inland_sea',label:'an inland sea',evidence:'inland sea',agrees:false}]})})});
      controller.init();await controller.readThesis();
      controller.dispose();
      process.stdout.write(JSON.stringify({shapes}));
    """)
    assert result == {'shapes': []}


def test_without_live_apply_nothing_changes_until_applied():
    result = _run(SETUP + """
      const controller=briefModule.create({document,state,storage,...timing,
        fetch:async()=>({ok:true,json:async()=>reading()})});
      controller.init();await controller.readThesis();
      const value=node('brief-geology-age').value;
      controller.dispose();
      process.stdout.write(JSON.stringify({value}));
    """)
    assert result == {'value': 'old'}
