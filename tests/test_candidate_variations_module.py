"""The variation choices: one shape, checked against the list the studio serves."""
import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

from world.variation_controls import AXES, catalog

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='Node exercises the browser module')
CATALOG = catalog()
CHOICES = {'axes': ['mountains', 'rift_relief'], 'strength': 2, 'ranking': 'fit', 'keep_disabled': True,
           'count': 6, 'dimensions': {'mountains': {'strength': .5, 'direction': 'increase'}},
           'amount_mode': 'relative', 'relative_percent': 10, 'trial_budget': 48, 'sequence_seed': 0}


def _run(script):
    source = textwrap.dedent(f"""
      const variations=require({json.dumps(str(ROOT / 'web' / 'candidate-variations.js'))});
      const CATALOG={json.dumps(CATALOG)};
      function control(id){{
        const attributes={{}};
        return {{id,value:'',checked:false,disabled:false,hidden:false,innerHTML:'',textContent:'',
          setAttribute(name,value){{attributes[name]=String(value);}},getAttribute:name=>attributes[name]??null,
          attributes,listeners:{{}},addEventListener(type,handler){{this.listeners[type]=handler;}},
          removeEventListener(type){{delete this.listeners[type];}}}};
      }}
      const ids=['candidate-variation-panel','candidate-variation-strength','candidate-variation-ranking',
        'candidate-variation-count','candidate-variation-amount-mode','candidate-variation-relative-field',
        'candidate-variation-relative-percent','candidate-variation-keep-disabled','candidate-variation-trials',
        'candidate-variation-sequence-source','candidate-variation-sequence-seed','candidate-variation-status',
        'candidate-variation-sampling','candidate-variation-sampling-status','candidate-variation-new-sequence',
        'candidate-dimension-rows','btn-variation-controls',
        ...CATALOG.dimensions.flatMap(row=>['candidate-variation-'+row.key,
          'candidate-dimension-'+row.key+'-strength','candidate-dimension-'+row.key+'-direction'])];
      const controls=Object.fromEntries(ids.map(id=>[id,control(id)]));
      const document={{getElementById:id=>controls[id]||null}};
      const fetches=[];
      const fetch=async url=>{{fetches.push(url);return {{ok:true,json:async()=>CATALOG}};}};
      (async()=>{{{script}}})().catch(error=>{{console.error(error);process.exit(1);}});
    """)
    result = subprocess.run([NODE, '-e', source], capture_output=True, text=True, timeout=60, cwd=ROOT)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or 'node failed')
    return json.loads(result.stdout)


def test_clean_keeps_the_served_values_and_refuses_anything_else_whole():
    bad = [None, [], {**CHOICES, 'axes': []}, {**CHOICES, 'axes': ['nope']}, {**CHOICES, 'strength': 1.5},
           {**CHOICES, 'count': 7}, {**CHOICES, 'trial_budget': 24, 'count': 48},
           {**CHOICES, 'relative_percent': 101}, {**CHOICES, 'amount_mode': 'loud'},
           {**CHOICES, 'dimensions': {'mountains': {'strength': 1, 'direction': 'up'}}},
           {**CHOICES, 'sequence_seed': -1}, {**CHOICES, 'keep_disabled': 'yes'}]
    result = _run(f"""
      const bad={json.dumps(bad)};
      process.stdout.write(JSON.stringify({{good:variations.clean({json.dumps(CHOICES)},CATALOG),
        shape:variations.clean({json.dumps({**CHOICES, 'strength': 1.5})}),
        bad:bad.map(raw=>variations.clean(raw,CATALOG)),
        neutral:variations.clean({json.dumps({**CHOICES, 'dimensions': {'relief': {'strength': 1, 'direction': 'both'}}})},CATALOG),
        request:variations.requestOptions({json.dumps(CHOICES)})}}));
    """)
    assert result['good'] == CHOICES
    assert result['shape']['strength'] == 1.5, 'before the list loads only the shape is checked'
    assert result['bad'] == [None] * len(bad)
    assert 'dimensions' not in result['neutral'], 'a dimension at 1× and either way is the default'
    assert result['request'] == {key: value for key, value in CHOICES.items() if key != 'count'}


def test_the_list_loads_once_on_first_open_and_restores_the_remembered_choices():
    result = _run(f"""
      const state={{candidateVariationOptions:{json.dumps(CHOICES)}}};let saves=0;
      const controller=variations.create({{document,state,fetch,saveWorkspace:()=>saves++}});
      controller.init();
      const before=fetches.length;
      await controller.forSearch();
      controls['btn-variation-controls'].listeners.click();controls['btn-variation-controls'].listeners.click();
      await controller.load();
      const shown={{strength:controls['candidate-variation-strength'].value,
        count:controls['candidate-variation-count'].value,
        mountains:controls['candidate-variation-mountains'].checked,
        coasts:controls['candidate-variation-coasts'].checked,
        direction:controls['candidate-dimension-mountains-direction'].value,
        percent:controls['candidate-variation-relative-percent'].value,
        mode:controls['candidate-variation-amount-mode'].value,
        trials:controls['candidate-variation-trials'].value,
        source:controls['candidate-variation-sequence-source'].value,
        seed:controls['candidate-variation-sequence-seed'].value,
        rows:controls['candidate-dimension-rows'].innerHTML}};
      process.stdout.write(JSON.stringify({{before,fetches,shown,search:controller.forSearch(),saves}}));
    """)
    assert result['before'] == 0, 'nothing is fetched until the panel is opened'
    assert result['fetches'] == ['/api/variation-controls']
    shown = result['shown']
    assert shown['strength'] == '2' and shown['count'] == '6' and shown['mountains'] and not shown['coasts']
    assert shown['direction'] == 'increase' and shown['percent'] == '10' and shown['mode'] == 'relative'
    assert (shown['trials'], shown['source'], shown['seed']) == ('48', 'custom', '0')
    assert all(f'data-variation-axis="{key}"' in shown['rows'] for key in AXES)
    assert result['search'] == {'options': {k: v for k, v in CHOICES.items() if k != 'count'}, 'count': 6}


def test_an_invalid_control_keeps_the_last_good_choices_and_names_the_fix():
    result = _run(f"""
      const state={{candidateVariationOptions:{json.dumps(CHOICES)}}};let saves=0;
      const controller=variations.create({{document,state,fetch,saveWorkspace:()=>saves++}});
      controller.init();await controller.load();
      controls['candidate-variation-relative-percent'].value='101';
      controls['candidate-variation-panel'].listeners.change();
      const kept=JSON.stringify(state.candidateVariationOptions)===JSON.stringify({json.dumps(CHOICES)});
      let percent='';try{{controller.forSearch();}}catch(error){{percent=error.message;}}
      controls['candidate-variation-relative-percent'].value='12.5';
      controls['candidate-variation-count'].value='48';
      controls['candidate-variation-trials'].value='24';
      let trials='';try{{controller.forSearch();}}catch(error){{trials=error.message;}}
      const opened=controls['candidate-variation-sampling'].getAttribute('open');
      controls['candidate-variation-trials'].value='auto';
      controls['candidate-variation-panel'].listeners.change();
      process.stdout.write(JSON.stringify({{kept,percent,trials,opened,saves,
        status:controls['candidate-variation-status'].textContent,chosen:state.candidateVariationOptions}}));
    """)
    assert result['kept'] and '1 to 100' in result['percent'] and 'trials' in result['trials']
    assert result['opened'] == ''
    assert result['status'] == '' and result['saves'] == 1
    assert result['chosen']['relative_percent'] == 12.5 and result['chosen']['count'] == 48
    assert 'trial_budget' not in result['chosen']


def test_a_recipe_applies_choices_checked_against_the_list_and_busy_locks_the_panel():
    result = _run(f"""
      const state={{}};let saves=0,changes=0;
      const controller=variations.create({{document,state,fetch,saveWorkspace:()=>saves++,onChange:()=>changes++}});
      controller.init();
      const early=controller.apply({json.dumps(CHOICES)});
      await controller.load();
      const refused=controller.apply({json.dumps({**CHOICES, 'strength': 1.5})});
      const chosen=controller.choices();
      controller.sync(true);
      const busy=['candidate-variation-strength','candidate-variation-mountains','candidate-variation-new-sequence']
        .map(id=>controls[id].disabled);
      controller.sync(false);
      controls['candidate-variation-new-sequence'].listeners.click();
      process.stdout.write(JSON.stringify({{early,refused,chosen,busy,saves,changes,
        sequence:state.candidateVariationOptions.sequence_seed}}));
    """)
    assert result['early'] is True and result['refused'] is False
    assert result['chosen'] == CHOICES
    assert result['busy'] == [True, True, True]
    assert result['saves'] == 2 and result['changes'] == 2
    assert result['sequence'] == 1, 'a new sequence is a fresh custom seed, not a search'
