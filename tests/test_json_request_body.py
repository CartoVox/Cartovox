"""Large JSON bodies keep ordinary JSON semantics without a giant envelope string."""
from node_helpers import run_commonjs, WEB


def test_large_nested_strings_unicode_and_repeated_values_round_trip():
    result = run_commonjs(WEB / 'shared-helpers.js', r'''
      const text='a'.repeat(65535)+'🌍"\\\\\n'.repeat(260000);
      const value={terrain_import:{name:'a"b.npz',data_url:text},again:text,
        array:[undefined,NaN,null],omitted:undefined,date:new Date('2026-10-21T00:00:00Z')};
      const body=api.jsonRequestBody(value);
      const decoded=JSON.parse(await body.text());
      return {blob:body instanceof Blob, type:body.type,
        exact:JSON.stringify(decoded)===JSON.stringify(value)};
    ''')
    assert result == {'blob':True, 'type':'application/json', 'exact':True}


def test_marker_like_author_text_is_never_substituted():
    result = run_commonjs(WEB / 'shared-helpers.js', r'''
      const value={'\u0000cartovox-body-1-0\u0000':'\u0000cartovox-body-1-',
        data_url:'a'.repeat(2**20)};
      return JSON.stringify(JSON.parse(await api.jsonRequestBody(value).text()))===JSON.stringify(value);
    ''')
    assert result is True


def test_small_bodies_and_invalid_cycles_keep_standard_json_behavior():
    result = run_commonjs(WEB / 'shared-helpers.js', '''
      const value={name:'a"b',count:3,empty:null};
      const cycle={};cycle.self=cycle;let circular=false;
      try {api.jsonRequestBody(cycle);}catch(error){circular=error instanceof TypeError;}
      return {same:api.jsonRequestBody(value)===JSON.stringify(value),circular};
    ''')
    assert result == {'same':True, 'circular':True}


def test_generation_omits_only_the_client_comparison_cache_without_mutating_the_upload():
    result = run_commonjs(WEB / 'generation-runner.js', '''
      const upload={name:'world.npz',data_url:'source',confirmed_inputs:{source:'source'},
        interpretation:{confirmed:true,preserve_world:true},guides:{tectonic:{data_url:'plates'}},
        drawn:{regions:[{name:'Authored coast'}]}};
      const payload=api.terrainGenerationUpload(upload);
      return {cache:!Object.hasOwn(payload,'confirmed_inputs'),
        original:upload.confirmed_inputs.source,
        rest:JSON.stringify(payload)===JSON.stringify({name:upload.name,data_url:upload.data_url,
          interpretation:upload.interpretation,guides:upload.guides,drawn:upload.drawn}),
        empty:api.terrainGenerationUpload(null)};
    ''')
    assert result == {'cache':True, 'original':'source', 'rest':True, 'empty':None}
