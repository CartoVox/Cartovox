"""Review filters stay separate from author choices and preserve cue identities."""
import json
from pathlib import Path

import pytest

from tests.test_candidate_results_module import _run,NODE

pytestmark=pytest.mark.skipif(not NODE,reason='Node exercises the production review helpers')
CUE={'kind':'setting','field':'settings.fluvial_erosion_scale','label':'River erosion strength: 1.4',
    'evidence':'river erosion strength 1.4','value':{'fluvial_erosion_scale':1.4},'agrees':False}


@pytest.mark.parametrize('raw,expected',[
    ({},True),({'query':'river strength'},True),({'query':' STRENGTH   river '},True),
    ({'query':'fluvial_erosion'},True),({'query':'1.4'},True),({'query':'moon'},False),
    ({'status':'pending'},True),({'status':'applied'},False),({'kind':'setting'},True),
    ({'kind':'planet'},False),({'status':'garbage','kind':'invalid'},True),
    ({'query':'river moon'},False),({'query':'   '},True),
])
def test_filters_match_all_query_terms_without_rewriting_cues(raw,expected):
    result=_run(f"""
      const tools=require('./web/brief-review-tools.js'),cue={json.dumps(CUE)},before=JSON.stringify(cue);
      const matches=tools.matches(cue,{json.dumps(raw)});
      process.stdout.write(JSON.stringify({{matches,unchanged:before===JSON.stringify(cue)}}));
    """)
    assert result=={'matches':expected,'unchanged':True}


def test_filter_codec_bounds_query_and_keeps_default_review_unfiltered():
    result=_run("""
      const tools=require('./web/brief-review-tools.js');
      process.stdout.write(JSON.stringify({defaults:tools.filters(),bounded:tools.filters({query:'a'.repeat(500),status:'pending',kind:'output',seed:99}),
        inactive:tools.active({query:'  '}),active:tools.active({status:'pending'})}));
    """)
    assert result['defaults']=={'query':'','status':'all','kind':'all'}
    assert result['bounded']=={'query':'a'*160,'status':'pending','kind':'output'}
    assert not result['inactive'] and result['active']


def test_already_set_and_legacy_brief_cues_keep_their_original_meanings():
    result=_run("""
      const tools=require('./web/brief-review-tools.js');
      const cue={field:'geology.age',value:'young',agrees:true};
      process.stdout.write(JSON.stringify([tools.matches(cue,{kind:'brief',status:'applied'}),tools.matches(cue,{status:'pending'})]));
    """)
    assert result==[True,False]


def test_filter_markup_escapes_query_and_localises_counts_and_option_labels():
    result=_run(r"""
      const tools=require('./web/brief-review-tools.js');
      globalThis.AtlasInterfaceLanguage={t:(key,values={})=>'Translated '+key.replace(/\{(\w+)\}/g,(_,key)=>values[key]??key)};
      process.stdout.write(JSON.stringify(tools.filterMarkup({query:'"><script>bad</script>',status:'pending',kind:'setting'},2,10)));
    """)
    assert '<script>' not in result and '&lt;script&gt;' in result
    assert 'Translated 2 of 10 suggestions match' in result and 'Translated Search suggestions' in result
    assert 'value="pending" selected' in result and 'value="setting" selected' in result


def test_every_built_in_geography_check_has_interface_words():
    from world.metrics import topology_check_specs
    from world.presets import PRESETS

    labels = {check['label'] for shape in PRESETS for planet in ('glaciated', 'tropical')
              for check in topology_check_specs(shape, planet)}
    for lang in ('en', 'de', 'es', 'fr', 'pl', 'pt'):
        catalog = json.loads((Path(__file__).resolve().parents[1] / 'web' / 'locales'
                              / f'{lang}.json').read_text(encoding='utf-8'))
        assert not labels.difference(catalog['messages']), lang
